from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_laptop_hunter.application.collector_run import CollectorRunCoordinator
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.domain.observations import ObservationResult
from ai_laptop_hunter.infrastructure.collector.protocol import (
    PROTOCOL_VERSION,
    DetailPlanMessage,
    ExhaustionReason,
    ListingAcceptedMessage,
    ListingDetailMessage,
    ListingDetailPayload,
    ListingSummaryMessage,
    ListingSummaryPayload,
    RunCancelledMessage,
    RunCompletedMessage,
    RunProgressMessage,
    RunStartedMessage,
    SearchDefinition,
    SummaryAckMessage,
    SummaryPhaseCompleteMessage,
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
    assert isinstance(disposition, SummaryAckMessage)
    assert _plan(first, "run-one").listing_ids == ("fixture1",)
    accepted = first.handle(_detail("run-one", "175 000 тг."))
    assert isinstance(accepted, ListingAcceptedMessage)
    assert accepted.is_new_listing is True
    assert accepted.counts_toward_limit is True
    first.handle(_completed("run-one", detail_count=1, processed_count=1))

    repeated = _coordinator(repository)
    _start(repeated, "run-two")
    unchanged = repeated.handle(_summary("run-two", "175 000 тг."))
    assert isinstance(unchanged, SummaryAckMessage)
    assert _plan(repeated, "run-two").listing_ids == ()
    repeated.handle(_completed("run-two", detail_count=0, processed_count=0))

    changed = _coordinator(repository)
    _start(changed, "run-three")
    changed_disposition = changed.handle(_summary("run-three", "160 000 тг."))
    assert isinstance(changed_disposition, SummaryAckMessage)
    assert _plan(changed, "run-three").listing_ids == ("fixture1",)
    changed_accepted = changed.handle(_detail("run-three", "160 000 тг."))
    assert isinstance(changed_accepted, ListingAcceptedMessage)
    assert changed_accepted.price_changed is True
    assert changed_accepted.counts_toward_limit is True
    changed.handle(_completed("run-three", detail_count=1, processed_count=1))

    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0] == 1
    connection.close()


def test_plan_budget_is_discovery_order_not_processed_count(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "target-run", max_detail_pages=1)

    first = coordinator.handle(_summary("target-run", "100 000 тг.", "fixture1"))
    assert isinstance(first, SummaryAckMessage)
    second = coordinator.handle(_summary("target-run", "90 000 тг.", "fixture2"))
    assert isinstance(second, SummaryAckMessage)
    assert _plan(coordinator, "target-run", discovered_count=2).listing_ids == ("fixture1",)
    accepted = coordinator.handle(_detail("target-run", "100 000 тг."))
    assert isinstance(accepted, ListingAcceptedMessage)
    assert accepted.counts_toward_limit is True

    connection.close()


@pytest.mark.parametrize("changed_count", [0, 4])
def test_snapshot_distinguishes_ten_read_details_from_changed_snapshots(
    tmp_path: Path, changed_count: int
) -> None:
    connection = initialize_database(tmp_path / "read-counts.sqlite3")
    repository = SQLiteListingRepository(connection)
    listing_ids = tuple(f"fixture{index}" for index in range(10))
    try:
        initial = _coordinator(repository)
        _start(initial, "initial-ten")
        for listing_id in listing_ids:
            initial.handle(_summary("initial-ten", "100 000 тг.", listing_id))
        assert _plan(initial, "initial-ten", discovered_count=10).listing_ids == listing_ids
        for listing_id in listing_ids:
            initial.handle(_detail("initial-ten", "100 000 тг.", listing_id))

        coordinator = _coordinator(repository)
        _start(coordinator, "read-ten")
        for listing_id in listing_ids:
            # A changed summary can request a detail whose immutable content is unchanged.
            summary = _summary("read-ten", "100 000 тг.", listing_id)
            coordinator.handle(summary.model_copy(update={
                "listing": summary.listing.model_copy(update={"title": "Updated search card"})
            }))
        assert _plan(coordinator, "read-ten", discovered_count=10).listing_ids == listing_ids
        for index, listing_id in enumerate(listing_ids):
            price = "90 000 тг." if index < changed_count else "100 000 тг."
            accepted = coordinator.handle(_detail("read-ten", price, listing_id))
            assert isinstance(accepted, ListingAcceptedMessage)
            assert accepted.created_snapshot is (index < changed_count)
            progress = coordinator.snapshot()
            assert progress.detail_count == index + 1
            assert progress.planned_count == 10
            assert progress.processed_count == min(index + 1, changed_count)

        coordinator.handle(RunCompletedMessage(
            type="run_completed",
            protocol_version=PROTOCOL_VERSION,
            request_id="read-ten-completed",
            run_id="read-ten",
            discovered_count=10,
            planned_count=10,
            detail_count=10,
            processed_count=changed_count,
            detail_budget=10,
            exhaustion_reason="target_reached",
        ))
        final = coordinator.snapshot()
        assert final.state == "completed"
        assert final.detail_count == 10
        assert final.planned_count == 10
        assert final.processed_count == changed_count
        assert final.exhaustion_reason == "target_reached"
        assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (
            10 + changed_count,
        )
    finally:
        connection.close()


@pytest.mark.parametrize("reject_out_of_order", [False, True])
def test_detail_plan_accepts_only_the_next_id_without_rejected_writes(
    tmp_path: Path, reject_out_of_order: bool
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    recorded: list[ObservationResult] = []
    repository = SQLiteListingRepository(connection)
    coordinator = CollectorRunCoordinator(repository, IngestOlxListing(repository), recorded.append)
    _start(coordinator, "ordered-run", max_detail_pages=3)
    for listing_id in ("fixture1", "fixture2", "fixture3"):
        coordinator.handle(_summary("ordered-run", "100 000 тг.", listing_id))
    assert _plan(coordinator, "ordered-run", 3).listing_ids == (
        "fixture1", "fixture2", "fixture3"
    )
    first = coordinator.handle(_detail("ordered-run", "100 000 тг."))
    assert isinstance(first, ListingAcceptedMessage)

    if reject_out_of_order:
        before_database = list(connection.iterdump())
        before_changes = connection.total_changes
        before_snapshot = coordinator.snapshot()
        with pytest.raises(SourceContractError, match="out of order"):
            coordinator.handle(_detail("ordered-run", "90 000 тг.", "fixture3"))
        assert list(connection.iterdump()) == before_database
        assert connection.total_changes == before_changes
        assert coordinator.snapshot() == before_snapshot
        assert len(recorded) == 1

    with pytest.raises(SourceContractError, match="repeated"):
        coordinator.handle(_detail("ordered-run", "100 000 тг."))
    for listing_id in ("fixture2", "fixture3"):
        accepted = coordinator.handle(_detail("ordered-run", "100 000 тг.", listing_id))
        assert isinstance(accepted, ListingAcceptedMessage)
        assert accepted.counts_toward_limit is True
    coordinator.handle(RunProgressMessage(
        type="run_progress",
        protocol_version=PROTOCOL_VERSION, request_id="ordered-progress", run_id="ordered-run",
        phase="detail", discovered_count=3, planned_count=3, detail_count=3,
        processed_count=3, detail_budget=3,
    ))
    coordinator.handle(RunCompletedMessage(
        type="run_completed",
        protocol_version=PROTOCOL_VERSION, request_id="ordered-completed", run_id="ordered-run",
        discovered_count=3, planned_count=3, detail_count=3, processed_count=3,
        detail_budget=3, exhaustion_reason="target_reached",
    ))
    assert coordinator.snapshot().completed == 3
    assert len(recorded) == 3
    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (3,)
    assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (3,)
    assert connection.execute("SELECT COUNT(*) FROM price_history").fetchone() == (0,)

    # Reuse the coordinator: a new run starts at position zero and ignores old-run details.
    _start(coordinator, "next-ordered-run", max_detail_pages=1)
    coordinator.handle(_summary("next-ordered-run", "90 000 тг."))
    assert _plan(coordinator, "next-ordered-run").listing_ids == ("fixture1",)
    before_changes = connection.total_changes
    assert coordinator.handle(_detail("ordered-run", "80 000 тг.")) is None
    assert connection.total_changes == before_changes
    accepted = coordinator.handle(_detail("next-ordered-run", "90 000 тг."))
    assert isinstance(accepted, ListingAcceptedMessage)
    assert accepted.price_changed is True
    coordinator.handle(_completed(
        "next-ordered-run", detail_count=1, processed_count=1, target_count=1
    ))
    connection.close()


def test_cancellation_is_terminal_and_clears_active_contract(tmp_path: Path) -> None:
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
    with pytest.raises(SourceContractError, match="No Chrome collection run is active"):
        coordinator.create_cancel_request()
    connection.close()


def test_local_transport_abort_allows_next_run_and_ignores_late_terminal_message(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "old-run")

    aborted = coordinator.abort_active("desktop_unavailable", "socket lost")
    assert aborted.state == "failed"
    same_run_late = RunCancelledMessage(
        type="run_cancelled",
        protocol_version=PROTOCOL_VERSION,
        request_id="late-before-reconnect",
        run_id="old-run",
    )
    assert coordinator.handle(same_run_late) is None
    assert coordinator.snapshot().state == "failed"

    _start(coordinator, "new-run")

    late = RunCancelledMessage(
        type="run_cancelled",
        protocol_version=PROTOCOL_VERSION,
        request_id="late-cancel",
        run_id="old-run",
    )
    assert coordinator.handle(late) is None
    assert coordinator.snapshot().run_id == "new-run"
    assert coordinator.snapshot().state == "summary"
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

    assert isinstance(disposition, SummaryAckMessage)
    assert _plan(coordinator, "city-run").listing_ids == ()
    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 0
    assert connection.execute("SELECT COUNT(*) FROM analysis_jobs").fetchone()[0] == 0
    connection.close()


def test_out_of_range_price_is_rejected_before_detail_and_analysis(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    coordinator = CollectorRunCoordinator(
        repository,
        IngestOlxListing(repository),
        minimum_price=100_000,
        maximum_price=200_000,
    )
    _start(coordinator, "price-run")

    disposition = coordinator.handle(_summary("price-run", "250 000 тг."))

    assert isinstance(disposition, SummaryAckMessage)
    assert _plan(coordinator, "price-run").listing_ids == ()
    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 0
    assert connection.execute("SELECT COUNT(*) FROM analysis_jobs").fetchone()[0] == 0
    connection.close()


def test_unrequested_or_mismatched_detail_is_rejected_without_database_writes(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "invalid-run")

    with pytest.raises(SourceContractError, match="out of sequence"):
        coordinator.handle(_detail("invalid-run", "100 000 тг."))
    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 0
    connection.close()


def test_duplicate_summary_and_unplanned_detail_are_rejected(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "plan-run", max_detail_pages=1)
    coordinator.handle(_summary("plan-run", "100 000 тг."))
    coordinator.handle(_summary("plan-run", "100 000 тг."))
    assert _plan(coordinator, "plan-run").listing_ids == ("fixture1",)
    with pytest.raises(SourceContractError, match="unrequested"):
        coordinator.handle(_detail("plan-run", "90 000 тг.").model_copy(update={
            "listing": _detail("plan-run", "90 000 тг.").listing.model_copy(update={
                "listing_id": "fixture2",
                "listing_url": LISTING_URL.replace("fixture1", "fixture2"),
            })
        }))
    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (0,)
    connection.close()


def test_one_id_with_inconsistent_summary_urls_is_source_error(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "identity-run")
    message = _summary("identity-run", "100 000 тг.")
    coordinator.handle(message)
    changed_url = message.model_copy(update={
        "listing": message.listing.model_copy(update={
            "listing_url": "https://www.olx.kz/d/obyavlenie/other-IDfixture1.html"
        })
    })
    with pytest.raises(SourceContractError, match="multiple URLs"):
        coordinator.handle(changed_url)
    connection.close()


def test_progress_counters_and_budget_have_one_meaning(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "progress-run", max_detail_pages=2)
    coordinator.handle(_summary("progress-run", "100 000 тг."))
    base = dict(type="run_progress", protocol_version=PROTOCOL_VERSION, request_id="progress-1",
                run_id="progress-run", discovered_count=1, planned_count=0, detail_count=0,
                processed_count=0, detail_budget=2)
    coordinator.handle(RunProgressMessage.model_validate({**base, "phase": "summary"}))
    assert coordinator.snapshot().total == 2
    _plan(coordinator, "progress-run")
    with pytest.raises(SourceContractError, match="counters"):
        coordinator.handle(RunProgressMessage.model_validate({**base, "phase": "detail"}))
    coordinator.handle(
        RunProgressMessage.model_validate({**base, "phase": "detail", "planned_count": 1})
    )
    assert coordinator.snapshot().total == 2
    connection.close()


def test_cancel_between_summary_and_detail_preserves_summary(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "cancel-between")
    coordinator.handle(_summary("cancel-between", "100 000 тг."))
    assert _plan(coordinator, "cancel-between").listing_ids == ("fixture1",)
    coordinator.cancel_active()
    assert coordinator.snapshot().state == "cancelled"
    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (0,)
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
    _plan(coordinator, "wake-run")

    coordinator.handle(_detail("wake-run", "100 000 тг."))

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
    _plan(initial, "soak-initial")
    initial.handle(_detail("soak-initial", "175 000 тг."))
    initial.handle(_completed("soak-initial", detail_count=1, processed_count=1))

    for index in range(100):
        coordinator = _coordinator(repository)
        run_id = f"soak-{index}"
        _start(coordinator, run_id)
        disposition = coordinator.handle(_summary(run_id, "175 000 тг."))
        assert isinstance(disposition, SummaryAckMessage)
        assert _plan(coordinator, run_id).listing_ids == ()
        coordinator.handle(_completed(run_id, detail_count=0, processed_count=0))

    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0] == 0
    assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    connection.close()


def _coordinator(
    repository: SQLiteListingRepository,
) -> CollectorRunCoordinator:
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


def _plan(
    coordinator: CollectorRunCoordinator, run_id: str, discovered_count: int = 1
) -> DetailPlanMessage:
    result = coordinator.handle(
        SummaryPhaseCompleteMessage(
            type="summary_phase_complete",
            protocol_version=PROTOCOL_VERSION,
            request_id=f"phase-{run_id}",
            run_id=run_id,
            discovered_count=discovered_count,
        )
    )
    assert isinstance(result, DetailPlanMessage)
    return result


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


def _detail(
    run_id: str, price_text: str, listing_id: str = "fixture1"
) -> ListingDetailMessage:
    return ListingDetailMessage(
        type="listing_detail",
        protocol_version=PROTOCOL_VERSION,
        request_id=f"detail-{run_id}",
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
    target_count: int = 10,
) -> RunCompletedMessage:
    reason: ExhaustionReason = (
        "target_reached" if processed_count == target_count else "results_exhausted"
    )
    return RunCompletedMessage(
        type="run_completed",
        protocol_version=PROTOCOL_VERSION,
        request_id=f"completed-{run_id}",
        run_id=run_id,
        discovered_count=1,
        detail_count=detail_count,
        processed_count=processed_count,
        planned_count=detail_count,
        detail_budget=target_count,
        exhaustion_reason=reason,
    )

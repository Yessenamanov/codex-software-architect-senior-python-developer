from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_laptop_hunter.application.collector_run import CollectorRunCoordinator
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.domain.observations import ObservationResult
from ai_laptop_hunter.infrastructure.collector.protocol import (
    PROTOCOL_VERSION,
    DetailAttemptStartedMessage,
    DetailPlanMessage,
    DetailSkippedAckMessage,
    DetailSkippedMessage,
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
    SearchPageCompleteMessage,
    SearchPageVerifiedMessage,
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
    accepted = _deliver_detail(first, _detail("run-one", "175 000 тг."))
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
    changed_accepted = _deliver_detail(changed, _detail("run-three", "160 000 тг."))
    assert isinstance(changed_accepted, ListingAcceptedMessage)
    assert changed_accepted.price_changed is True
    assert changed_accepted.counts_toward_limit is True
    changed.handle(_completed("run-three", detail_count=1, processed_count=1))

    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 1
    assert connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0] == 1
    connection.close()


def test_reserve_plan_preserves_order_and_stops_at_successful_processed_target(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "target-run", max_detail_pages=1)

    first = coordinator.handle(_summary("target-run", "100 000 тг.", "fixture1"))
    assert isinstance(first, SummaryAckMessage)
    second = coordinator.handle(_summary("target-run", "90 000 тг.", "fixture2"))
    assert isinstance(second, SummaryAckMessage)
    assert _plan(coordinator, "target-run", discovered_count=2).listing_ids == (
        "fixture1", "fixture2"
    )
    accepted = _deliver_detail(coordinator, _detail("target-run", "100 000 тг."))
    assert isinstance(accepted, ListingAcceptedMessage)
    assert accepted.counts_toward_limit is True
    before = list(connection.iterdump())
    with pytest.raises(SourceContractError):
        _deliver_detail(coordinator, _detail("target-run", "90 000 тг.", "fixture2"))
    assert list(connection.iterdump()) == before
    assert coordinator.snapshot().processed_count == 1
    assert coordinator.snapshot().detail_attempt_count == 1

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
            _deliver_detail(initial, _detail("initial-ten", "100 000 тг.", listing_id))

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
            accepted = _deliver_detail(coordinator, _detail("read-ten", price, listing_id))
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
            summaries_discovered=10,
            planned_count=10,
            detail_accepted_count=10,
            processed_count=changed_count,
            target_processed_count=10,
            exhaustion_reason="results_exhausted",
            search_pages_scanned=1, candidate_count=10,
        detail_attempt_count=10, detail_skipped_count=0,
    ))
        final = coordinator.snapshot()
        assert final.state == "completed"
        assert final.detail_count == 10
        assert final.planned_count == 10
        assert final.processed_count == changed_count
        assert final.exhaustion_reason == "results_exhausted"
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
    first = _deliver_detail(coordinator, _detail("ordered-run", "100 000 тг."))
    assert isinstance(first, ListingAcceptedMessage)

    if reject_out_of_order:
        before_database = list(connection.iterdump())
        before_changes = connection.total_changes
        before_snapshot = coordinator.snapshot()
        with pytest.raises(SourceContractError, match="out.of.order"):
            _deliver_detail(coordinator, _detail("ordered-run", "90 000 тг.", "fixture3"))
        assert list(connection.iterdump()) == before_database
        assert connection.total_changes == before_changes
        assert coordinator.snapshot() == before_snapshot
        assert len(recorded) == 1

    with pytest.raises(SourceContractError, match="attempt"):
        _deliver_detail(coordinator, _detail("ordered-run", "100 000 тг."))
    for listing_id in ("fixture2", "fixture3"):
        accepted = _deliver_detail(coordinator, _detail("ordered-run", "100 000 тг.", listing_id))
        assert isinstance(accepted, ListingAcceptedMessage)
        assert accepted.counts_toward_limit is True
    coordinator.handle(RunProgressMessage(
        type="run_progress",
        protocol_version=PROTOCOL_VERSION, request_id="ordered-progress", run_id="ordered-run",
        phase="detail", summaries_discovered=3, planned_count=3, detail_accepted_count=3,
        processed_count=3, target_processed_count=3,
        search_pages_scanned=1, candidate_count=3,
        detail_attempt_count=3, detail_skipped_count=0,
    ))
    coordinator.handle(RunCompletedMessage(
        type="run_completed",
        protocol_version=PROTOCOL_VERSION, request_id="ordered-completed", run_id="ordered-run",
        summaries_discovered=3, planned_count=3, detail_accepted_count=3, processed_count=3,
        target_processed_count=3, exhaustion_reason="target_reached",
        search_pages_scanned=1, candidate_count=3,
        detail_attempt_count=3, detail_skipped_count=0,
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
    assert _deliver_detail(coordinator, _detail("ordered-run", "80 000 тг.")) is None
    assert connection.total_changes == before_changes
    accepted = _deliver_detail(coordinator, _detail("next-ordered-run", "90 000 тг."))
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


@pytest.mark.parametrize("detail_price", [90_000, 140_000])
def test_newer_detail_price_outside_bounds_is_persisted_but_reserve_fills_target(
    tmp_path: Path, detail_price: int,
) -> None:
    connection = initialize_database(tmp_path / "changed-detail-bounds.sqlite3")
    repository = SQLiteListingRepository(connection)
    coordinator = CollectorRunCoordinator(
        repository, IngestOlxListing(repository), minimum_price=100_000, maximum_price=130_000,
        clock=lambda: NOW,
    )
    try:
        _start(coordinator, "changed-detail-bounds", max_detail_pages=1)
        for listing_id in ("fixture1", "fixture2"):
            coordinator.handle(_summary("changed-detail-bounds", "120000 тг.", listing_id))
        assert _plan(coordinator, "changed-detail-bounds", 2).listing_ids == (
            "fixture1", "fixture2",
        )
        outside = _deliver_detail(
            coordinator, _detail("changed-detail-bounds", f"{detail_price} тг.", "fixture1"),
        )
        assert isinstance(outside, ListingAcceptedMessage)
        assert outside.created_snapshot and not outside.counts_toward_limit
        assert coordinator.snapshot().detail_accepted_count == 1
        assert coordinator.snapshot().processed_count == 0
        assert connection.execute(
            "SELECT current_price_minor FROM advertisements WHERE listing_id='fixture1'"
        ).fetchone() == (detail_price,)
        assert connection.execute(
            "SELECT price_minor FROM listing_snapshots WHERE listing_id='fixture1'"
        ).fetchall() == [(detail_price,)]
        reserve = _deliver_detail(
            coordinator, _detail("changed-detail-bounds", "120000 тг.", "fixture2"),
        )
        assert isinstance(reserve, ListingAcceptedMessage)
        assert reserve.created_snapshot and reserve.counts_toward_limit
        before = coordinator.snapshot()
        assert before.detail_attempt_count == before.detail_accepted_count == 2
        assert before.processed_count == before.target_processed_count == 1
        with pytest.raises(SourceContractError):
            _deliver_detail(coordinator, _detail("changed-detail-bounds", "120000 тг.", "fixture2"))
        assert coordinator.snapshot() == before
        assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (2,)
        coordinator.handle(RunCompletedMessage(
            type="run_completed", protocol_version=PROTOCOL_VERSION,
            request_id="changed-detail-bounds-done", run_id="changed-detail-bounds",
            search_pages_scanned=1, summaries_discovered=2, candidate_count=2, planned_count=2,
            detail_attempt_count=2, detail_accepted_count=2, detail_skipped_count=0,
            processed_count=1, target_processed_count=1, exhaustion_reason="target_reached",
        ))
        assert coordinator.snapshot().state == "completed"
    finally:
        connection.close()


def test_unrequested_or_mismatched_detail_is_rejected_without_database_writes(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "invalid-run")

    with pytest.raises(SourceContractError, match="out of sequence"):
        _deliver_detail(coordinator, _detail("invalid-run", "100 000 тг."))
    assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 0
    connection.close()


def test_duplicate_summary_and_unplanned_detail_are_rejected(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    _start(coordinator, "plan-run", max_detail_pages=1)
    coordinator.handle(_summary("plan-run", "100 000 тг."))
    coordinator.handle(_summary("plan-run", "100 000 тг."))
    assert _plan(coordinator, "plan-run").listing_ids == ("fixture1",)
    coordinator.handle(DetailAttemptStartedMessage(
        type="detail_attempt_started", protocol_version=PROTOCOL_VERSION,
        request_id="attempt-plan", run_id="plan-run", listing_id="fixture1", attempt_number=1,
    ))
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
                run_id="progress-run", summaries_discovered=1, candidate_count=1,
                search_pages_scanned=0, planned_count=0, detail_attempt_count=0,
                detail_accepted_count=0, detail_skipped_count=0,
                processed_count=0, target_processed_count=2)
    coordinator.handle(RunProgressMessage.model_validate({**base, "phase": "summary"}))
    assert coordinator.snapshot().total == 2
    _plan(coordinator, "progress-run")
    with pytest.raises(SourceContractError, match="counters"):
        coordinator.handle(RunProgressMessage.model_validate({**base, "phase": "detail"}))
    coordinator.handle(
        RunProgressMessage.model_validate({
            **base, "phase": "detail", "planned_count": 1, "search_pages_scanned": 1
        })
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

    _deliver_detail(coordinator, _detail("wake-run", "100 000 тг."))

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
    _deliver_detail(initial, _detail("soak-initial", "175 000 тг."))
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
    return CollectorRunCoordinator(repository, IngestOlxListing(repository), clock=lambda: NOW)


def _start(
    coordinator: CollectorRunCoordinator,
    run_id: str,
    max_detail_pages: int = 10,
    *,
    verify_page: bool = True,
    backfill_start_page: int = 2,
) -> None:
    coordinator.create_run_request(
        (SearchDefinition(search_id="notebooks", url="https://www.olx.kz/list/q-notebook/?search%5Bprivate_business%5D=private"),),
        NOW + timedelta(minutes=10),
        max_detail_pages=max_detail_pages,
        navigation_timeout_ms=30_000,
        minimum_delay_ms=1_000,
        run_id=run_id,
        backfill_start_page=backfill_start_page,
    )
    coordinator.handle(
        RunStartedMessage(
            type="run_started",
            protocol_version=PROTOCOL_VERSION,
            request_id=f"started-{run_id}",
            run_id=run_id,
        )
    )

    if verify_page:
        coordinator.handle(_page(run_id, 1))


def _plan(
    coordinator: CollectorRunCoordinator, run_id: str, discovered_count: int = 1
) -> DetailPlanMessage:
    coordinator.handle(SearchPageCompleteMessage(
        type="search_page_complete", protocol_version=PROTOCOL_VERSION,
        request_id=f"page-complete-{run_id}", run_id=run_id,
        page_number=1, discovered_count=discovered_count, has_next_page=False,
    ))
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
        parser_contract_version="olx.kz-2026-10-03.1",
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
        parser_contract_version="olx.kz-2026-10-03.1",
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
        summaries_discovered=1,
        detail_accepted_count=detail_count,
        processed_count=processed_count,
        planned_count=detail_count,
        target_processed_count=target_count,
        exhaustion_reason=reason,
        search_pages_scanned=1, candidate_count=detail_count,
        detail_attempt_count=detail_count, detail_skipped_count=0,
    )


def _deliver_detail(
    coordinator: CollectorRunCoordinator, detail: ListingDetailMessage
) -> object:
    # Deliberately invalid details still exercise the original fail-closed checks.
    if coordinator.snapshot().state == "detail" and detail.run_id == coordinator.snapshot().run_id:
        coordinator.handle(DetailAttemptStartedMessage(
            type="detail_attempt_started", protocol_version=PROTOCOL_VERSION,
            request_id=f"attempt-{detail.request_id}-{detail.listing.listing_id}",
            run_id=detail.run_id, listing_id=detail.listing.listing_id, attempt_number=1,
        ))
    return coordinator.handle(detail)



def _page(run_id: str, number: int) -> SearchPageVerifiedMessage:
    return SearchPageVerifiedMessage(
        type="search_page_verified", protocol_version=PROTOCOL_VERSION,
        request_id=f"verified-{run_id}-{number}", run_id=run_id,
        search_id="notebooks", page_number=number,
        page_url=("https://www.olx.kz/list/q-notebook/"
                  f"?search%5Bprivate_business%5D=private&page={number}"),
        private_active=True, business_active=False, all_active=False,
    )


def _finish_page(
    coordinator: CollectorRunCoordinator, run_id: str, page: int, discovered: int,
    *, has_next: bool = True,
) -> None:
    coordinator.handle(SearchPageCompleteMessage(
        type="search_page_complete", protocol_version=PROTOCOL_VERSION,
        request_id=f"complete-{run_id}-{page}", run_id=run_id,
        page_number=page, discovered_count=discovered, has_next_page=has_next,
    ))


def _attempt(
    coordinator: CollectorRunCoordinator, run_id: str, listing_id: str, number: int = 1,
) -> None:
    coordinator.handle(DetailAttemptStartedMessage(
        type="detail_attempt_started", protocol_version=PROTOCOL_VERSION,
        request_id=f"attempt-{run_id}-{listing_id}-{number}", run_id=run_id,
        listing_id=listing_id, attempt_number=number,
    ))


def test_private_page_proof_precedes_every_accepted_summary(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "private-proof.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    try:
        _start(coordinator, "private", verify_page=False)
        with pytest.raises(SourceContractError, match="Частные"):
            coordinator.handle(_summary("private", "100 000 тг."))
        assert coordinator.snapshot().summaries_discovered == 0
        with pytest.raises(SourceContractError, match="Частные"):
            coordinator.handle(_page("private", 1).model_copy(update={
                "page_url": "https://www.olx.kz/list/q-notebook/?search[private_business]=business"
            }))
        coordinator.handle(_page("private", 1))
        coordinator.handle(_summary("private", "100 000 тг."))
        with pytest.raises(SourceContractError, match="not complete"):
            coordinator.handle(SummaryPhaseCompleteMessage(
                type="summary_phase_complete", protocol_version=PROTOCOL_VERSION,
                request_id="premature-phase", run_id="private", discovered_count=1,
            ))
        _finish_page(coordinator, "private", 1, 1)
        with pytest.raises(SourceContractError, match="Частные"):
            coordinator.handle(_summary("private", "90000 тг.", "fixture2"))
        assert coordinator.snapshot().summaries_discovered == 1
        assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (0,)
    finally:
        connection.close()


def test_multi_page_overlap_deduplicates_and_partial_resume_preserves_unfinished_page(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "page-overlap.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    try:
        _start(coordinator, "pages", backfill_start_page=7)
        coordinator.handle(_summary("pages", "100000 тг.", "fixture1"))
        _finish_page(coordinator, "pages", 1, 1)
        with pytest.raises(SourceContractError):
            coordinator.handle(_page("pages", 2))
        coordinator.handle(_page("pages", 7))
        coordinator.handle(_summary("pages", "100000 тг.", "fixture1"))
        coordinator.handle(_summary("pages", "100000 тг.", "fixture2"))
        _finish_page(coordinator, "pages", 7, 2)
        coordinator.handle(_page("pages", 8))
        coordinator.handle(_summary("pages", "100000 тг.", "fixture3"))
        _finish_page(coordinator, "pages", 8, 3)
        coordinator.handle(SummaryPhaseCompleteMessage(
            type="summary_phase_complete", protocol_version=PROTOCOL_VERSION,
            request_id="pages-phase", run_id="pages", discovered_count=3,
        ))
        _deliver_detail(coordinator, _detail("pages", "100000 тг.", "fixture1"))
        _deliver_detail(coordinator, _detail("pages", "100000 тг.", "fixture2"))
        snapshot = coordinator.complete_time_budget()
        assert snapshot.state == "completed" and snapshot.exhaustion_reason == "time_budget_reached"
        assert snapshot.search_pages_scanned == 3 and snapshot.summaries_discovered == 3
        assert snapshot.processed_count == snapshot.detail_accepted_count == 2
        assert snapshot.next_backfill_page == 8
        assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (2,)
    finally:
        connection.close()


def test_reserve_fills_target_after_removed_and_bounded_navigation_failure(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "reserve-skips.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    try:
        _start(coordinator, "reserve", max_detail_pages=2)
        for index in range(1, 5):
            coordinator.handle(_summary("reserve", "100000 тг.", f"fixture{index}"))
        plan = _plan(coordinator, "reserve", 4)
        assert plan.listing_ids == ("fixture1", "fixture2", "fixture3", "fixture4")
        assert plan.target_processed_count == 2 and plan.max_detail_attempts == 6
        _attempt(coordinator, "reserve", "fixture1")
        skipped = coordinator.handle(DetailSkippedMessage(
            type="detail_skipped", protocol_version=PROTOCOL_VERSION,
            request_id="removed", run_id="reserve", listing_id="fixture1",
            reason="listing_removed", result_code="listing_removed", navigation_attempt_count=1,
        ))
        assert isinstance(skipped, DetailSkippedAckMessage)
        for number in (1, 2, 3):
            _attempt(coordinator, "reserve", "fixture2", number)
        skipped = coordinator.handle(DetailSkippedMessage(
            type="detail_skipped", protocol_version=PROTOCOL_VERSION,
            request_id="unavailable", run_id="reserve", listing_id="fixture2",
            reason="navigation_unavailable", result_code="navigation_timeout",
            navigation_attempt_count=3,
        ))
        assert isinstance(skipped, DetailSkippedAckMessage)
        for listing_id in ("fixture3", "fixture4"):
            accepted = _deliver_detail(coordinator, _detail("reserve", "100000 тг.", listing_id))
            assert isinstance(accepted, ListingAcceptedMessage) and accepted.counts_toward_limit
        coordinator.handle(RunCompletedMessage(
            type="run_completed", protocol_version=PROTOCOL_VERSION,
            request_id="reserve-completed", run_id="reserve", search_pages_scanned=1,
            summaries_discovered=4, candidate_count=4, planned_count=4,
            detail_attempt_count=6, detail_accepted_count=2, detail_skipped_count=2,
            processed_count=2, target_processed_count=2, exhaustion_reason="target_reached",
        ))
        assert coordinator.snapshot().detail_attempt_count == 6
        persisted = connection.execute(
            "SELECT listing_id FROM advertisements ORDER BY listing_id"
        ).fetchall()
        assert persisted == [("fixture3",), ("fixture4",)]
        assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (2,)
    finally:
        connection.close()


@pytest.mark.parametrize("invalid", ["wrong_id", "wrong_reason", "wrong_attempts"])
def test_invalid_skip_does_not_advance_or_write(tmp_path: Path, invalid: str) -> None:
    connection = initialize_database(tmp_path / "invalid-skip.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    try:
        _start(coordinator, "invalid-skip", max_detail_pages=1)
        coordinator.handle(_summary("invalid-skip", "100000 тг."))
        _plan(coordinator, "invalid-skip")
        _attempt(coordinator, "invalid-skip", "fixture1")
        before = coordinator.snapshot()
        updates: dict[str, dict[str, object]] = {
            "wrong_id": {"listing_id": "fixture2"},
            "wrong_reason": {"reason": "navigation_unavailable"},
            "wrong_attempts": {"navigation_attempt_count": 2},
        }
        message = DetailSkippedMessage(
            type="detail_skipped", protocol_version=PROTOCOL_VERSION,
            request_id="invalid-skip-msg", run_id="invalid-skip", listing_id="fixture1",
            reason="listing_removed", result_code="listing_removed", navigation_attempt_count=1,
        ).model_copy(update=updates[invalid])
        with pytest.raises(SourceContractError, match="skip"):
            coordinator.handle(message)
        assert coordinator.snapshot() == before
        assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (0,)
        accepted = coordinator.handle(_detail("invalid-skip", "100000 тг."))
        assert isinstance(accepted, ListingAcceptedMessage) and accepted.counts_toward_limit
    finally:
        connection.close()


def test_time_budget_during_navigation_counts_attempt_without_phantom_result(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "partial-attempt.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    try:
        _start(coordinator, "partial", max_detail_pages=2)
        for listing_id in ("fixture1", "fixture2"):
            coordinator.handle(_summary("partial", "100000 тг.", listing_id))
        _plan(coordinator, "partial", 2)
        _deliver_detail(coordinator, _detail("partial", "100000 тг."))
        _attempt(coordinator, "partial", "fixture2")
        result = coordinator.complete_time_budget()
        assert result.exhaustion_reason == "time_budget_reached" and result.state == "completed"
        assert result.detail_attempt_count == 2
        assert result.detail_accepted_count == result.processed_count == 1
        assert result.detail_skipped_count == 0
        assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (1,)
    finally:
        connection.close()


def test_stale_refresh_is_bounded_and_appended_after_fresh_reserve(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "stale-detail.sqlite3")
    repository = SQLiteListingRepository(connection)
    try:
        initial = _coordinator(repository)
        _start(initial, "old-details")
        for listing_id in ("fixture1", "fixture2", "fixture3"):
            initial.handle(_summary("old-details", "100000 тг.", listing_id))
        _plan(initial, "old-details", 3)
        for listing_id in ("fixture1", "fixture2", "fixture3"):
            _deliver_detail(initial, _detail("old-details", "100000 тг.", listing_id))
        later = NOW + timedelta(days=8)
        refreshed = CollectorRunCoordinator(
            repository, IngestOlxListing(repository), clock=lambda: later,
        )
        _start(refreshed, "stale-bounded", max_detail_pages=1)
        for listing_id in ("fixture1", "fixture2", "fixture3", "fixture4", "fixture5"):
            refreshed.handle(_summary("stale-bounded", "100000 тг.", listing_id))
        plan = _plan(refreshed, "stale-bounded", 5)
        assert plan.listing_ids == ("fixture4", "fixture5", "fixture1", "fixture2")
        assert refreshed.snapshot().candidate_count == 2
        assert plan.max_detail_attempts == 4
    finally:
        connection.close()


def test_explicit_business_detail_mismatch_revokes_private_summary_without_listing_write(
    tmp_path: Path,
) -> None:
    from test_market_summary import _coordinator as market_coordinator

    from ai_laptop_hunter.infrastructure.collector.protocol import SellerScopeMismatchMessage

    connection = initialize_database(tmp_path / "source-mismatch.sqlite3")
    coordinator = market_coordinator(connection, [NOW])
    try:
        _start(coordinator, "business-mismatch")
        summary = _summary("business-mismatch", "100000 тг.")
        coordinator.handle(summary.model_copy(update={
            "listing": summary.listing.model_copy(update={"location_date_text": "Экибастуз"})
        }))
        assert connection.execute(
            "SELECT source_scope FROM market_summaries WHERE listing_id='fixture1'"
        ).fetchone() == ("private_verified",)
        _plan(coordinator, "business-mismatch")
        _attempt(coordinator, "business-mismatch", "fixture1")
        coordinator.handle(SellerScopeMismatchMessage(
            type="seller_scope_mismatch", protocol_version=PROTOCOL_VERSION,
            request_id="scope-mismatch", run_id="business-mismatch", listing_id="fixture1",
        ))
        snapshot = coordinator.snapshot()
        assert snapshot.state == "failed" and snapshot.error_code == "seller_scope_mismatch"
        assert snapshot.detail_attempt_count == 1
        assert snapshot.detail_accepted_count == snapshot.detail_skipped_count == 0
        assert snapshot.processed_count == 0
        assert connection.execute(
            "SELECT source_scope FROM market_summaries WHERE listing_id='fixture1'"
        ).fetchone() == ("legacy_unverified",)
        assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (0,)
        assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (0,)
    finally:
        connection.close()


@pytest.mark.parametrize("attempt", [2, 3])
def test_retry_attempt_cannot_start_without_its_predecessor(tmp_path: Path, attempt: int) -> None:
    connection = initialize_database(tmp_path / "attempt-sequence.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    try:
        _start(coordinator, "attempt-sequence")
        coordinator.handle(_summary("attempt-sequence", "100000 тг."))
        _plan(coordinator, "attempt-sequence")
        before = coordinator.snapshot()
        with pytest.raises(SourceContractError, match="attempt"):
            _attempt(coordinator, "attempt-sequence", "fixture1", attempt)
        assert coordinator.snapshot() == before
        assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (0,)
    finally:
        connection.close()


@pytest.mark.parametrize("removed", [False, True])
def test_bounded_historical_skip_advances_without_a_phantom_success(
    tmp_path: Path, removed: bool,
) -> None:
    connection = initialize_database(tmp_path / "historical-skipped.sqlite3")
    coordinator = _coordinator(SQLiteListingRepository(connection))
    try:
        _start(coordinator, "historical-skip", max_detail_pages=1)
        _finish_page(coordinator, "historical-skip", 1, 0)
        coordinator.handle(_page("historical-skip", 2))
        for listing_id in ("fixture1", "fixture2"):
            coordinator.handle(_summary("historical-skip", "100000 тг.", listing_id))
        _finish_page(coordinator, "historical-skip", 2, 2)
        plan = coordinator.handle(SummaryPhaseCompleteMessage(
            type="summary_phase_complete", protocol_version=PROTOCOL_VERSION,
            request_id="historical-phase", run_id="historical-skip", discovered_count=2,
        ))
        assert isinstance(plan, DetailPlanMessage) and len(plan.listing_ids) == 2
        attempts = 1 if removed else 3
        for number in range(1, attempts + 1):
            _attempt(coordinator, "historical-skip", "fixture1", number)
        coordinator.handle(DetailSkippedMessage(
            type="detail_skipped", protocol_version=PROTOCOL_VERSION,
            request_id="historical-skipped", run_id="historical-skip", listing_id="fixture1",
            reason="listing_removed" if removed else "navigation_unavailable",
            result_code="listing_removed" if removed else "navigation_timeout",
            navigation_attempt_count=attempts,
        ))
        _deliver_detail(coordinator, _detail("historical-skip", "100000 тг.", "fixture2"))
        coordinator.handle(RunCompletedMessage(
            type="run_completed", protocol_version=PROTOCOL_VERSION,
            request_id="historical-done", run_id="historical-skip", search_pages_scanned=2,
            summaries_discovered=2, candidate_count=2, planned_count=2,
            detail_attempt_count=attempts + 1, detail_accepted_count=1, detail_skipped_count=1,
            processed_count=1, target_processed_count=1, exhaustion_reason="target_reached",
        ))
        assert coordinator.snapshot().next_backfill_page == 3
        assert connection.execute(
            "SELECT listing_id FROM advertisements"
        ).fetchall() == [("fixture2",)]
    finally:
        connection.close()


def test_full_history_wrap_revisits_a_bounded_navigation_skip(tmp_path: Path) -> None:
    from ai_laptop_hunter.infrastructure.repositories.collector_discovery import (
        SQLiteCollectorDiscoveryRepository,
    )

    connection = initialize_database(tmp_path / "historical-wrap.sqlite3")
    repository = SQLiteListingRepository(connection)
    discovery = SQLiteCollectorDiscoveryRepository(connection)
    search_url = "https://www.olx.kz/list/q-notebook/?search[private_business]=private"
    try:
        discovery.complete("ekibastuz", search_url, 7)
        first_page = discovery.start_page("ekibastuz", search_url)
        assert first_page == 6
        coordinator = _coordinator(repository)
        _start(coordinator, "history-end", max_detail_pages=1, backfill_start_page=first_page)
        _finish_page(coordinator, "history-end", 1, 0)
        coordinator.handle(_page("history-end", first_page))
        coordinator.handle(_summary("history-end", "100000 тг."))
        _finish_page(coordinator, "history-end", first_page, 1, has_next=False)
        plan = coordinator.handle(SummaryPhaseCompleteMessage(
            type="summary_phase_complete", protocol_version=PROTOCOL_VERSION,
            request_id="history-end-phase", run_id="history-end", discovered_count=1,
        ))
        assert isinstance(plan, DetailPlanMessage) and plan.listing_ids == ("fixture1",)
        for attempt in (1, 2, 3):
            _attempt(coordinator, "history-end", "fixture1", attempt)
        coordinator.handle(DetailSkippedMessage(
            type="detail_skipped", protocol_version=PROTOCOL_VERSION,
            request_id="history-end-skip", run_id="history-end", listing_id="fixture1",
            reason="navigation_unavailable", result_code="navigation_timeout",
            navigation_attempt_count=3,
        ))
        coordinator.handle(RunCompletedMessage(
            type="run_completed", protocol_version=PROTOCOL_VERSION,
            request_id="history-end-done", run_id="history-end", search_pages_scanned=2,
            summaries_discovered=1, candidate_count=1, planned_count=1,
            detail_attempt_count=3, detail_accepted_count=0, detail_skipped_count=1,
            processed_count=0, target_processed_count=1, exhaustion_reason="results_exhausted",
        ))
        assert coordinator.snapshot().next_backfill_page == 2
        discovery.complete("ekibastuz", search_url, coordinator.snapshot().next_backfill_page)
        next_page = discovery.start_page("ekibastuz", search_url)
        assert next_page == 2
        revisit = _coordinator(repository)
        _start(revisit, "history-wrap", max_detail_pages=1, backfill_start_page=next_page)
        _finish_page(revisit, "history-wrap", 1, 0)
        revisit.handle(_page("history-wrap", next_page))
        revisit.handle(_summary("history-wrap", "100000 тг."))
        _finish_page(revisit, "history-wrap", next_page, 1)
        retry_plan = revisit.handle(SummaryPhaseCompleteMessage(
            type="summary_phase_complete", protocol_version=PROTOCOL_VERSION,
            request_id="history-wrap-phase", run_id="history-wrap", discovered_count=1,
        ))
        assert isinstance(retry_plan, DetailPlanMessage)
        assert retry_plan.listing_ids == ("fixture1",)
        assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (0,)
    finally:
        connection.close()


def test_stale_refresh_counts_only_a_genuinely_new_changed_snapshot(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "stale-changed.sqlite3")
    repository = SQLiteListingRepository(connection)
    try:
        initial = _coordinator(repository)
        _start(initial, "before-stale")
        for listing_id in ("fixture1", "fixture2"):
            initial.handle(_summary("before-stale", "100000 тг.", listing_id))
        _plan(initial, "before-stale", 2)
        for listing_id in ("fixture1", "fixture2"):
            _deliver_detail(initial, _detail("before-stale", "100000 тг.", listing_id))
        later = NOW + timedelta(days=8)
        refresh = CollectorRunCoordinator(
            repository, IngestOlxListing(repository), clock=lambda: later
        )
        _start(refresh, "stale-changed", max_detail_pages=1)
        for listing_id in ("fixture1", "fixture2"):
            refresh.handle(_summary("stale-changed", "100000 тг.", listing_id))
        assert _plan(refresh, "stale-changed", 2).listing_ids == ("fixture1", "fixture2")
        unchanged = _detail("stale-changed", "100000 тг.").model_copy(update={"observed_at": later})
        accepted = _deliver_detail(refresh, unchanged)
        assert isinstance(accepted, ListingAcceptedMessage)
        assert not accepted.created_snapshot and not accepted.counts_toward_limit
        assert refresh.snapshot().processed_count == 0
        changed = _detail("stale-changed", "90000 тг.", "fixture2").model_copy(
            update={"observed_at": later}
        )
        accepted = _deliver_detail(refresh, changed)
        assert isinstance(accepted, ListingAcceptedMessage)
        assert accepted.created_snapshot and accepted.counts_toward_limit
        assert refresh.snapshot().detail_accepted_count == 2
        assert refresh.snapshot().processed_count == 1
        assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone() == (3,)
        assert not repository.detail_refresh_due("fixture1", later - timedelta(days=7))
    finally:
        connection.close()

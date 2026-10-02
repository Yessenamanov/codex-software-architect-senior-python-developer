import sqlite3
import time
from collections.abc import Callable
from concurrent.futures import CancelledError
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import pytest

from ai_laptop_hunter.application.analysis_worker import (
    AnalysisJobProcessor,
    AnalysisWorkerRuntime,
)
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.config.models import ApplicationSettings
from ai_laptop_hunter.domain.listings import ListingDetails, ListingSummary
from ai_laptop_hunter.domain.observations import ListingObservation, ObservationResult
from ai_laptop_hunter.domain.sellers import SellerEligibility
from ai_laptop_hunter.infrastructure.repositories.analysis_jobs import (
    SQLiteAnalysisJobRepository,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database

NOW = datetime(2026, 9, 8, 10, 0, tzinfo=UTC)
PHOTO_URL = "https://fixture.apollo.olxcdn.com/one.jpg"


class _SuccessfulPipeline:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self.listing_ids: list[str] = []

    def execute(
        self, listing: ListingDetails, snapshot_id: int, completed_at: datetime
    ) -> tuple[int, object]:
        self.listing_ids.append(listing.source_id)
        cursor = self._connection.execute(
            """
            INSERT INTO analysis_runs (
                listing_id, snapshot_id, analyzer_version, rating_version, completed_at,
                confidence, rating, explanation_json, extracted_attributes_json
            ) VALUES (?, ?, 'test', 'test', ?, NULL, NULL, '{}', '{}')
            """,
            (listing.source_id, snapshot_id, completed_at.isoformat()),
        )
        assert cursor.lastrowid is not None
        self._connection.commit()
        return int(cursor.lastrowid), object()


class _CancelledPipeline:
    def execute(
        self, listing: ListingDetails, snapshot_id: int, completed_at: datetime
    ) -> tuple[int, object]:
        raise CancelledError


class _CooperativePipeline:
    def __init__(self, cancellation_requested: Callable[[], bool]) -> None:
        self.started = Event()
        self._cancellation_requested = cancellation_requested

    def execute(
        self, listing: ListingDetails, snapshot_id: int, completed_at: datetime
    ) -> tuple[int, object]:
        self.started.set()
        while not self._cancellation_requested():
            time.sleep(0.01)
        raise CancelledError


class _TestAnalysisRuntime(AnalysisWorkerRuntime):
    def __init__(self, settings: ApplicationSettings, root: Path) -> None:
        super().__init__(settings, root, root / "unused-knowledge.json")

    def _create_processor(
        self,
        connection: sqlite3.Connection,
        jobs: SQLiteAnalysisJobRepository,
    ) -> AnalysisJobProcessor:
        return AnalysisJobProcessor(
            jobs,
            _SuccessfulPipeline(connection),
            max_attempts=3,
            retry_delay=timedelta(minutes=5),
        )


class _CancellableAnalysisRuntime(AnalysisWorkerRuntime):
    pipeline: _CooperativePipeline

    def __init__(self, settings: ApplicationSettings, root: Path) -> None:
        super().__init__(settings, root, root / "unused-knowledge.json")
        self.pipeline = _CooperativePipeline(self._cancellation_requested)

    def _create_processor(
        self,
        connection: sqlite3.Connection,
        jobs: SQLiteAnalysisJobRepository,
    ) -> AnalysisJobProcessor:
        return AnalysisJobProcessor(
            jobs,
            self.pipeline,
            max_attempts=3,
            retry_delay=timedelta(minutes=5),
        )


def test_new_snapshots_are_queued_once_and_completed_by_the_processor(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    listing_repository = SQLiteListingRepository(connection)
    first = _ingest(listing_repository)
    repeated = _ingest(listing_repository)

    assert first.created_snapshot is True
    assert repeated.created_snapshot is False
    assert connection.execute("SELECT COUNT(*) FROM analysis_jobs").fetchone()[0] == 1

    pipeline = _SuccessfulPipeline(connection)
    wakes: list[str] = []
    processor = AnalysisJobProcessor(
        SQLiteAnalysisJobRepository(connection),
        pipeline,
        max_attempts=3,
        retry_delay=timedelta(minutes=5),
        on_success=lambda: wakes.append(
            str(connection.execute("SELECT status FROM analysis_jobs").fetchone()[0])
        ),
    )
    assert processor.run_next(NOW) == ("listing1", None)
    assert pipeline.listing_ids == ["listing1"]
    assert wakes == ["succeeded"]
    assert connection.execute(
        "SELECT status, attempt_count, analysis_run_id FROM analysis_jobs"
    ).fetchone() == ("succeeded", 1, 1)
    connection.close()


def test_failed_jobs_retry_then_recover_after_process_interruption(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    _ingest(SQLiteListingRepository(connection))
    jobs = SQLiteAnalysisJobRepository(connection)

    first = jobs.claim_next(NOW)
    assert first is not None
    assert (
        jobs.fail(
            first.id,
            RuntimeError("temporary failure\nwith detail"),
            NOW,
            max_attempts=3,
            retry_delay=timedelta(minutes=5),
        )
        == "pending"
    )
    assert jobs.claim_next(NOW + timedelta(minutes=4)) is None
    second = jobs.claim_next(NOW + timedelta(minutes=5))
    assert second is not None
    assert second.attempt_count == 2

    assert jobs.recover_interrupted(NOW + timedelta(minutes=6)) == 1
    recovered = jobs.claim_next(NOW + timedelta(minutes=6))
    assert recovered is not None
    assert recovered.attempt_count == 3
    assert (
        jobs.fail(
            recovered.id,
            RuntimeError("permanent failure"),
            NOW + timedelta(minutes=6),
            max_attempts=3,
            retry_delay=timedelta(minutes=5),
        )
        == "failed"
    )
    assert connection.execute(
        "SELECT status, attempt_count, last_error FROM analysis_jobs"
    ).fetchone() == ("failed", 3, "permanent failure")
    connection.close()


def test_cancelled_job_returns_to_queue_without_consuming_attempt(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    _ingest(SQLiteListingRepository(connection))
    processor = AnalysisJobProcessor(
        SQLiteAnalysisJobRepository(connection),
        _CancelledPipeline(),
        max_attempts=3,
        retry_delay=timedelta(minutes=5),
    )

    with pytest.raises(CancelledError):
        processor.run_next(NOW)

    assert connection.execute(
        "SELECT status, attempt_count, started_at FROM analysis_jobs"
    ).fetchone() == ("pending", 0, None)
    connection.close()


def test_queue_diagnostics_distinguishes_retries_from_terminal_failures(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    _ingest(SQLiteListingRepository(connection))
    jobs = SQLiteAnalysisJobRepository(connection)
    assert jobs.diagnostics().retrying_count == 0
    assert jobs.diagnostics().last_error is None
    job = jobs.claim_next(NOW)
    assert job is not None
    retry_at = NOW + timedelta(minutes=5)
    jobs.fail(
        job.id,
        RuntimeError("OCR inference timed out"),
        NOW,
        max_attempts=2,
        retry_delay=timedelta(minutes=5),
    )
    queued = jobs.diagnostics()
    assert queued.retrying_count == 1
    assert queued.failed_count == 0
    assert queued.next_retry_at == retry_at
    assert queued.last_error == "OCR inference timed out"
    assert jobs.diagnostics() == queued
    job = jobs.claim_next(retry_at)
    assert job is not None
    jobs.fail(
        job.id,
        RuntimeError("OCR inference timed out"),
        retry_at,
        max_attempts=2,
        retry_delay=timedelta(minutes=5),
    )
    terminal = jobs.diagnostics()
    assert terminal.retrying_count == 0
    assert terminal.failed_count == 1
    assert terminal.next_retry_at is None
    assert terminal.last_error == "OCR inference timed out"
    connection.close()


def test_runtime_restores_persisted_delayed_retry_reason_after_restart(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        olx=replace(base.olx, enabled=True),
        analysis_worker=replace(base.analysis_worker, enabled=True),
    )
    connection = initialize_database(settings.storage.database_path)
    _ingest(SQLiteListingRepository(connection))
    jobs = SQLiteAnalysisJobRepository(connection)
    job = jobs.claim_next(NOW)
    assert job is not None
    now = datetime.now(UTC).replace(microsecond=0)
    jobs.fail(
        job.id,
        RuntimeError("OCR inference timed out"),
        now,
        max_attempts=3,
        retry_delay=timedelta(minutes=5),
    )
    connection.close()
    runtime = _TestAnalysisRuntime(settings, tmp_path)
    runtime.start()
    try:
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and runtime.snapshot().state != "retrying":
            time.sleep(0.02)
        snapshot = runtime.snapshot()
        assert snapshot.state == "retrying"
        assert snapshot.processed_count == 0
        assert snapshot.retrying_count == 1
        assert snapshot.next_retry_at == now + timedelta(minutes=5)
        assert snapshot.last_error == "OCR inference timed out"
        runtime.pause()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and runtime.snapshot().state != "paused":
            time.sleep(0.02)
        assert runtime.snapshot().state == "paused"
        assert runtime.snapshot().next_retry_at == snapshot.next_retry_at
    finally:
        runtime.stop(timeout=1)


def test_seller_ineligible_snapshot_is_recorded_without_becoming_claimable(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "application.sqlite3")
    SQLiteListingRepository(connection).record_observation(
        ListingObservation(
            listing_id="blocked",
            source_url="https://www.olx.kz/d/obyavlenie/example-IDblocked.html",
            title="Filtered listing",
            description=None,
            price_minor=100_000,
            currency_code="KZT",
            location_text="Example city",
            published_at_text="Today",
            photo_urls=(PHOTO_URL,),
            observed_at=NOW,
            eligibility_status=SellerEligibility.FILTERED_BLACKLIST,
            eligibility_reason="manual blacklist",
        )
    )

    jobs = SQLiteAnalysisJobRepository(connection)
    assert jobs.claim_next(NOW) is None
    assert connection.execute("SELECT status, attempt_count FROM analysis_jobs").fetchone() == (
        "ineligible",
        0,
    )
    connection.close()


def test_runtime_processes_durable_backlog_and_stops_cleanly(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        olx=replace(base.olx, enabled=True),
        analysis_worker=replace(base.analysis_worker, enabled=True),
    )
    connection = initialize_database(settings.storage.database_path)
    _ingest(SQLiteListingRepository(connection))
    connection.execute("UPDATE analysis_jobs SET available_at = '2026-09-08T00:00:00+00:00'")
    connection.commit()
    connection.close()
    runtime = _TestAnalysisRuntime(settings, tmp_path)

    runtime.start()
    try:
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if runtime.snapshot().processed_count == 1:
                break
            time.sleep(0.02)
        assert runtime.snapshot().processed_count == 1
        verification = initialize_database(settings.storage.database_path)
        assert verification.execute(
            "SELECT status, attempt_count FROM analysis_jobs"
        ).fetchone() == ("succeeded", 1)
        verification.close()
    finally:
        runtime.stop(timeout=1)

    assert runtime.snapshot().state == "idle"


def test_runtime_pause_keeps_backlog_quiet_until_resume(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        olx=replace(base.olx, enabled=True),
        analysis_worker=replace(base.analysis_worker, enabled=True),
    )
    connection = initialize_database(settings.storage.database_path)
    _ingest(SQLiteListingRepository(connection))
    connection.execute("UPDATE analysis_jobs SET available_at = '2026-09-08T00:00:00+00:00'")
    connection.commit()
    connection.close()
    runtime = _TestAnalysisRuntime(settings, tmp_path)
    runtime.pause()
    runtime.start()
    try:
        time.sleep(0.1)
        assert runtime.snapshot().state == "paused"
        assert runtime.snapshot().processed_count == 0
        runtime.resume()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and runtime.snapshot().processed_count == 0:
            time.sleep(0.02)
        assert runtime.snapshot().processed_count == 1
    finally:
        runtime.stop(timeout=1)


def test_runtime_pause_interrupts_active_work_and_releases_job(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        olx=replace(base.olx, enabled=True),
        analysis_worker=replace(base.analysis_worker, enabled=True),
    )
    connection = initialize_database(settings.storage.database_path)
    _ingest(SQLiteListingRepository(connection))
    connection.execute("UPDATE analysis_jobs SET available_at = '2026-09-08T00:00:00+00:00'")
    connection.commit()
    connection.close()
    runtime = _CancellableAnalysisRuntime(settings, tmp_path)

    runtime.start()
    assert runtime.pipeline.started.wait(1)
    runtime.pause()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and runtime.snapshot().state != "paused":
        time.sleep(0.02)

    assert runtime.snapshot().state == "paused"
    verification = initialize_database(settings.storage.database_path)
    assert verification.execute(
        "SELECT status, attempt_count, started_at FROM analysis_jobs"
    ).fetchone() == ("pending", 0, None)
    verification.close()
    time.sleep(0.05)
    assert runtime.snapshot().processed_count == 0

    runtime.stop(timeout=1)
    assert runtime._thread is None


def test_runtime_stop_interrupts_work_and_releases_durable_job(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        olx=replace(base.olx, enabled=True),
        analysis_worker=replace(base.analysis_worker, enabled=True),
    )
    connection = initialize_database(settings.storage.database_path)
    _ingest(SQLiteListingRepository(connection))
    connection.execute("UPDATE analysis_jobs SET available_at = '2026-09-08T00:00:00+00:00'")
    connection.commit()
    connection.close()
    runtime = _CancellableAnalysisRuntime(settings, tmp_path)

    runtime.start()
    assert runtime.pipeline.started.wait(1)
    runtime.stop(timeout=1)

    assert runtime._thread is None
    verification = initialize_database(settings.storage.database_path)
    assert verification.execute(
        "SELECT status, attempt_count, started_at FROM analysis_jobs"
    ).fetchone() == ("pending", 0, None)
    verification.close()


def _ingest(repository: SQLiteListingRepository) -> ObservationResult:
    details = ListingDetails(
        source_id="listing1",
        source_url="https://www.olx.kz/d/obyavlenie/example-IDlisting1.html",
        title="Example laptop",
        price_text="100 000 тг.",
        description="16 GB RAM",
        published_at_text="Today",
        photo_urls=(PHOTO_URL,),
    )
    return IngestOlxListing(repository).execute(
        ListingSummary(
            source_id=details.source_id,
            source_url=details.source_url,
            title=details.title,
            price_text=details.price_text,
            location_date_text="Example city",
            image_url=PHOTO_URL,
        ),
        details,
        NOW,
    )

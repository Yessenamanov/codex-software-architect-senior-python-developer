"""Durable background execution of the listing photo-analysis pipeline."""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Callable
from concurrent.futures import CancelledError
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Protocol, cast

from ai_laptop_hunter.application.analysis_persistence import AnalyzeListingSnapshot
from ai_laptop_hunter.application.analyzer import EvidenceFirstAnalyzer
from ai_laptop_hunter.application.listing_analysis import ListingAnalysisService
from ai_laptop_hunter.application.listing_photo_analysis import AnalyzeListingPhotos
from ai_laptop_hunter.config.models import ApplicationSettings
from ai_laptop_hunter.domain.hardware import HardwareCatalog
from ai_laptop_hunter.domain.listings import ListingDetails
from ai_laptop_hunter.infrastructure.knowledge_base.json_file import load_knowledge_base
from ai_laptop_hunter.infrastructure.ocr.process import PaddleOcrProcessClient
from ai_laptop_hunter.infrastructure.olx.photos import (
    OlxPhotoDownloader,
    PhotoDownloadLimits,
    cleanup_stale_photo_batches,
)
from ai_laptop_hunter.infrastructure.repositories.analysis import SQLiteAnalysisRepository
from ai_laptop_hunter.infrastructure.repositories.analysis_jobs import SQLiteAnalysisJobRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database

LOGGER = logging.getLogger(__name__)
_UNSET = object()
_OCR_TIMEOUT_SECONDS = 300.0


class AnalysisPipeline(Protocol):
    def execute(
        self, listing: ListingDetails, snapshot_id: int, completed_at: datetime
    ) -> tuple[int, object]: ...


@dataclass(frozen=True, slots=True)
class AnalysisWorkerSnapshot:
    state: str
    enabled: bool
    processed_count: int
    failed_count: int
    current_listing_id: str | None
    last_error: str | None
    retrying_count: int = 0
    terminal_failed_count: int = 0
    next_retry_at: datetime | None = None


class AnalysisJobProcessor:
    """Process one claimed job while preserving retry and terminal failure evidence."""

    def __init__(
        self,
        jobs: SQLiteAnalysisJobRepository,
        pipeline: AnalysisPipeline,
        *,
        max_attempts: int,
        retry_delay: timedelta,
        on_success: Callable[[], None] | None = None,
    ) -> None:
        self._jobs = jobs
        self._pipeline = pipeline
        self._max_attempts = max_attempts
        self._retry_delay = retry_delay
        self._on_success = on_success

    def recover(self, recovered_at: datetime) -> int:
        return self._jobs.recover_interrupted(recovered_at)

    def run_next(self, started_at: datetime) -> tuple[str, str | None] | None:
        job = self._jobs.claim_next(started_at)
        if job is None:
            return None
        try:
            analysis_run_id, _ = self._pipeline.execute(
                job.listing,
                job.snapshot_id,
                datetime.now(UTC),
            )
            self._jobs.complete(job.id, analysis_run_id, datetime.now(UTC))
            if self._on_success is not None:
                try:
                    self._on_success()
                except Exception:
                    LOGGER.exception("Deal refresh wake failed after persisted analysis")
            return job.listing.source_id, None
        except CancelledError:
            self._jobs.release(job.id, datetime.now(UTC))
            raise
        except Exception as error:  # One listing must never stop the worker.
            status = self._jobs.fail(
                job.id,
                error,
                datetime.now(UTC),
                max_attempts=self._max_attempts,
                retry_delay=self._retry_delay,
            )
            LOGGER.warning(
                "Listing analysis %s for %s: %s",
                "failed" if status == "failed" else "will retry",
                job.listing.source_id,
                error,
            )
            return job.listing.source_id, str(error)

    def next_available_at(self) -> datetime | None:
        return self._jobs.next_available_at()


AnalysisProcessorFactoryResult = (
    AnalysisJobProcessor | tuple[AnalysisJobProcessor, PaddleOcrProcessClient]
)


class AnalysisWorkerRuntime:
    """Own the durable queue while Paddle inference lives in one spawned child process."""

    def __init__(
        self,
        settings: ApplicationSettings,
        application_data: Path,
        knowledge_base_path: Path,
        ocr_models_path: Path | None = None,
        *,
        hardware_catalog: HardwareCatalog | None = None,
        on_analysis_succeeded: Callable[[], None] | None = None,
    ) -> None:
        self._settings = settings
        self._application_data = application_data
        self._knowledge_base_path = knowledge_base_path
        self._hardware_catalog = hardware_catalog
        self._on_analysis_succeeded = on_analysis_succeeded
        self._ocr_models_path = (
            ocr_models_path
            if ocr_models_path is not None
            else application_data / "ocr-runtime" / "paddlex" / "official_models"
        )
        enabled = settings.analysis_worker.enabled and settings.olx.enabled
        if not settings.analysis_worker.enabled:
            error = "Анализ фотографий отключён в локальной конфигурации"
        elif not settings.olx.enabled:
            error = "Анализ фотографий отключён до подтверждения режима OLX"
        else:
            error = None
        self._snapshot = AnalysisWorkerSnapshot(
            state="starting" if enabled else "disabled",
            enabled=enabled,
            processed_count=0,
            failed_count=0,
            current_listing_id=None,
            last_error=error,
        )
        self._snapshot_lock = Lock()
        self._wake_requested = Event()
        self._stop_requested = Event()
        self._pause_requested = Event()
        self._cancel_requested = Event()
        self._thread: Thread | None = None

    def start(self) -> None:
        if not self.snapshot().enabled:
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_requested.clear()
        self._wake_requested.set()
        self._thread = Thread(target=self._thread_main, name="listing-analysis", daemon=True)
        self._thread.start()

    def request_run(self) -> None:
        """Wake the worker after ingestion; durable SQLite state remains authoritative."""
        if self.snapshot().enabled:
            self._wake_requested.set()

    def pause(self) -> None:
        """Stop new jobs and abort active OCR through controlled child termination."""
        self._pause_requested.set()
        self._cancel_requested.set()
        self._wake_requested.set()

    def resume(self) -> None:
        self._cancel_requested.clear()
        self._pause_requested.clear()
        self._wake_requested.set()

    def cancel(self) -> None:
        """Stop new jobs and abort active OCR; cancelled durable work is released."""
        self._pause_requested.set()
        self._cancel_requested.set()
        self._wake_requested.set()

    def stop(self, timeout: float = 30) -> None:
        self._stop_requested.set()
        self._cancel_requested.set()
        self._wake_requested.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if not thread.is_alive():
                self._thread = None

    def snapshot(self) -> AnalysisWorkerSnapshot:
        with self._snapshot_lock:
            return self._snapshot

    def _thread_main(self) -> None:
        connection: sqlite3.Connection | None = None
        ocr: PaddleOcrProcessClient | None = None
        try:
            connection = initialize_database(self._settings.storage.database_path)
            jobs = SQLiteAnalysisJobRepository(connection)
            recovered = jobs.recover_interrupted(datetime.now(UTC))
            if recovered:
                LOGGER.warning("Recovered %s interrupted listing analysis job(s)", recovered)
            created = self._create_processor(connection, jobs)
            if isinstance(created, AnalysisJobProcessor):
                processor = created
            else:
                processor, ocr = created
            self._replace_snapshot(state="idle", last_error=None)
            while not self._stop_requested.is_set():
                self._wake_requested.clear()
                if self._pause_requested.is_set():
                    self._replace_snapshot(state="paused", current_listing_id=None)
                    self._wake_requested.wait()
                    continue
                try:
                    outcome = processor.run_next(datetime.now(UTC))
                except CancelledError:
                    self._replace_snapshot(state="paused", current_listing_id=None)
                    continue
                if outcome is not None:
                    listing_id, error = outcome
                    current = self.snapshot()
                    queue = jobs.diagnostics()
                    self._replace_snapshot(
                        state="retrying" if queue.retrying_count else "idle",
                        processed_count=current.processed_count + (error is None),
                        failed_count=current.failed_count + (error is not None),
                        current_listing_id=listing_id,
                        last_error=queue.last_error,
                        retrying_count=queue.retrying_count,
                        terminal_failed_count=queue.failed_count,
                        next_retry_at=queue.next_retry_at,
                    )
                    continue
                next_available_at = processor.next_available_at()
                queue = jobs.diagnostics()
                self._replace_snapshot(
                    state="retrying" if queue.retrying_count else "idle",
                    current_listing_id=None,
                    last_error=queue.last_error,
                    retrying_count=queue.retrying_count,
                    terminal_failed_count=queue.failed_count,
                    next_retry_at=queue.next_retry_at,
                )
                wait_seconds = _wait_seconds(next_available_at, datetime.now(UTC))
                self._wake_requested.wait(wait_seconds)
        except Exception as error:  # Thread boundary keeps an actionable diagnostic state.
            LOGGER.exception("Listing analysis worker failed")
            self._replace_snapshot(state="failed", current_listing_id=None, last_error=str(error))
        finally:
            if ocr is not None:
                ocr.close()
            if connection is not None:
                connection.close()

    def _create_processor(
        self,
        connection: sqlite3.Connection,
        jobs: SQLiteAnalysisJobRepository,
    ) -> AnalysisProcessorFactoryResult:
        _prepare_private_ocr_runtime(self._application_data / "ocr-runtime")
        worker = self._settings.analysis_worker
        photo_cache = self._application_data / "cache" / "olx-photos"
        removed = cleanup_stale_photo_batches(photo_cache)
        if removed:
            LOGGER.info("Removed %s stale OLX photo batch(es)", removed)
        ocr = PaddleOcrProcessClient(
            language=worker.ocr_language,
            device=worker.ocr_device,
            model_root=self._ocr_models_path,
            timeout_seconds=_OCR_TIMEOUT_SECONDS,
            cancellation_requested=self._cancellation_requested,
        )
        pipeline = AnalyzeListingPhotos(
            OlxPhotoDownloader(
                photo_cache,
                PhotoDownloadLimits(
                    max_images=worker.max_images,
                    max_bytes_per_image=worker.max_bytes_per_image,
                    max_total_bytes=worker.max_total_bytes,
                    timeout_seconds=worker.download_timeout_seconds,
                ),
                cancellation_requested=self._cancellation_requested,
            ),
            ocr,
            AnalyzeListingSnapshot(
                ListingAnalysisService(
                    EvidenceFirstAnalyzer(self._hardware_catalog),
                    load_knowledge_base(self._knowledge_base_path),
                ),
                SQLiteAnalysisRepository(connection),
            ),
        )
        return (
            AnalysisJobProcessor(
                jobs,
                pipeline,
                max_attempts=worker.max_attempts,
                retry_delay=timedelta(seconds=worker.retry_delay_seconds),
                on_success=self._on_analysis_succeeded,
            ),
            ocr,
        )

    def _cancellation_requested(self) -> bool:
        return self._stop_requested.is_set() or self._cancel_requested.is_set()

    def _replace_snapshot(
        self,
        *,
        state: str | None = None,
        processed_count: int | None = None,
        failed_count: int | None = None,
        current_listing_id: str | None = None,
        last_error: str | None | object = _UNSET,
        retrying_count: int | None = None,
        terminal_failed_count: int | None = None,
        next_retry_at: datetime | None | object = _UNSET,
    ) -> None:
        with self._snapshot_lock:
            current = self._snapshot
            self._snapshot = AnalysisWorkerSnapshot(
                state=current.state if state is None else state,
                enabled=current.enabled,
                processed_count=(
                    current.processed_count if processed_count is None else processed_count
                ),
                failed_count=current.failed_count if failed_count is None else failed_count,
                current_listing_id=current_listing_id,
                last_error=(
                    current.last_error if last_error is _UNSET else cast(str | None, last_error)
                ),
                retrying_count=(
                    current.retrying_count if retrying_count is None else retrying_count
                ),
                terminal_failed_count=(
                    current.terminal_failed_count
                    if terminal_failed_count is None
                    else terminal_failed_count
                ),
                next_retry_at=(
                    current.next_retry_at
                    if next_retry_at is _UNSET
                    else cast(datetime | None, next_retry_at)
                ),
            )


def _prepare_private_ocr_runtime(root: Path) -> None:
    home = root / "home"
    cache = home / ".cache"
    paddlex = root / "paddlex"
    for directory in (home, cache, paddlex):
        directory.mkdir(parents=True, exist_ok=True)
    os.environ["USERPROFILE"] = str(home)
    os.environ["XDG_CACHE_HOME"] = str(cache)
    os.environ["PADDLE_PDX_CACHE_HOME"] = str(paddlex)
    os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "BOS")


def _wait_seconds(next_available_at: datetime | None, now: datetime) -> float | None:
    if next_available_at is None:
        return None
    return max(0.0, (next_available_at - now).total_seconds())

"""Long-lived desktop runtime for scheduled Chrome collector runs."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Protocol, cast
from urllib.parse import urlencode, urljoin

from ai_laptop_hunter.application.collector_run import (
    CollectorRunCoordinator,
    CollectorRunSnapshot,
    ExhaustionReason,
)
from ai_laptop_hunter.application.collector_service import ChromeCollectorRunService
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.application.market_summary import ObserveMarketSummary
from ai_laptop_hunter.application.summary_detail_plan import PlanSummaryDetails
from ai_laptop_hunter.config.models import ApplicationSettings, SearchSettings
from ai_laptop_hunter.config.runtime_paths import resolve_runtime_paths
from ai_laptop_hunter.domain.errors import ConfigurationError, PersistenceError
from ai_laptop_hunter.domain.geography import (
    canonicalize_owner_cities,
    normalize_city,
    resolve_marketplace_city,
)
from ai_laptop_hunter.domain.observations import ObservationResult
from ai_laptop_hunter.domain.quick_sale import QuickSaleMarketEstimator
from ai_laptop_hunter.domain.summary_pre_rank import SummaryPreRanker
from ai_laptop_hunter.infrastructure.collector.loopback import ChromeCollectorLoopbackServer
from ai_laptop_hunter.infrastructure.collector.pairing import PairingTokenStore
from ai_laptop_hunter.infrastructure.collector.protocol import (
    ClientMessage,
    SearchDefinition,
    ServerMessage,
)
from ai_laptop_hunter.infrastructure.knowledge_base.json_file import load_knowledge_base
from ai_laptop_hunter.infrastructure.repositories.collector_discovery import (
    SQLiteCollectorDiscoveryRepository,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.market_summaries import (
    SQLiteMarketSummaryRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.infrastructure.static_knowledge.deal_policy_json import load_deal_policy
from ai_laptop_hunter.infrastructure.static_knowledge.hardware_json import load_hardware_catalog

LOGGER = logging.getLogger(__name__)
_UNSET = object()


class DownstreamWorkRuntime(Protocol):
    def pause(self) -> None: ...
    def resume(self) -> None: ...
    def cancel(self) -> None: ...


def _select_city(cities: tuple[str, ...], last_successful_city: str | None) -> str:
    """Rotate in current owner order, returning the current configured value."""
    cities = canonicalize_owner_cities(cities)
    if not cities:
        raise ConfigurationError("Выберите хотя бы один город для сбора OLX в настройках")
    if last_successful_city is not None:
        previous = normalize_city(last_successful_city)
        for index, city in enumerate(cities):
            if normalize_city(city) == previous:
                return cities[(index + 1) % len(cities)]
    return cities[0]


@dataclass(frozen=True, slots=True)
class CollectorRuntimeSnapshot:
    state: str
    enabled: bool
    paused: bool
    connected: bool
    last_success_at: datetime | None
    error: str | None
    phase: str | None
    completed: int
    total: int
    detail_count: int = 0
    planned_count: int = 0
    processed_count: int = 0
    exhaustion_reason: ExhaustionReason | None = None
    search_pages_scanned: int = 0
    detail_attempt_count: int = 0
    detail_accepted_count: int = 0
    detail_skipped_count: int = 0
    target_processed_count: int = 0


class ChromeCollectorRuntime:
    """Own the collector event loop and its thread-confined SQLite connection."""

    def __init__(
        self,
        settings: ApplicationSettings,
        application_data: Path,
        observation_recorded: Callable[[ObservationResult], None] | None = None,
        downstream_work: DownstreamWorkRuntime | None = None,
        run_completed: Callable[[], None] | None = None,
    ) -> None:
        self._settings = settings
        # When both are needed, always acquire _settings_lock before _state_lock.
        self._settings_lock = Lock()
        self._pairing_store = PairingTokenStore(application_data / "collector" / "pairing.json")
        self._state_store = _RuntimeStateStore(application_data / "collector" / "state.json")
        self._state_lock = Lock()
        self._observation_recorded = observation_recorded
        self._downstream_work = downstream_work
        self._run_completed = run_completed
        try:
            paused, last_success, self._last_successful_city = self._state_store.load()
            state_error = None
        except PersistenceError as error:
            paused, last_success = False, None
            self._last_successful_city = None
            state_error = str(error)
        enabled = settings.chrome_collector.enabled and settings.olx.enabled
        initial_error: str | None
        if not settings.chrome_collector.enabled:
            initial_state = "disabled"
            initial_error = "Chrome collector отключён в локальной конфигурации"
        elif not settings.olx.enabled:
            initial_state = "disabled"
            initial_error = "Сбор OLX отключён в локальной конфигурации"
        else:
            initial_state = "starting"
            initial_error = state_error
        self._snapshot = CollectorRuntimeSnapshot(
            state=initial_state,
            enabled=enabled,
            paused=paused,
            connected=False,
            last_success_at=last_success,
            error=initial_error,
            phase=None,
            completed=0,
            total=0,
        )
        self._last_finished_at: datetime | None = last_success
        self._snapshot_lock = Lock()
        self._run_requested = Event()
        self._stop_requested = Event()
        self._thread: Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._active_run: asyncio.Task[CollectorRunSnapshot] | None = None
        self._active_run_city: str | None = None
        self._active_run_cancelled = Event()
        self._service: ChromeCollectorRunService | None = None
        self._discovery: SQLiteCollectorDiscoveryRepository | None = None
        self._active_search_url: str | None = None
        if paused and self._downstream_work is not None:
            self._downstream_work.pause()

    def start(self) -> None:
        if not self.snapshot().enabled:
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_requested.clear()
        self._thread = Thread(target=self._thread_main, name="chrome-collector", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10) -> None:
        self._run_requested.clear()
        with self._state_lock:
            self._stop_requested.set()
            self._active_run_cancelled.set()
        if self._downstream_work is not None:
            self._downstream_work.cancel()
        self._request_active_cancel()
        loop = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(lambda: None)
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if not thread.is_alive():
                self._thread = None
            else:
                self._replace_snapshot(
                    state="failed",
                    error="Chrome collector did not stop within the shutdown timeout",
                )

    def request_run(self) -> None:
        with self._settings_lock, self._state_lock:
            snapshot = self.snapshot()
            if not snapshot.enabled or snapshot.paused or snapshot.state == "running":
                return
            try:
                self._prepare_search(self._settings)
            except ConfigurationError as error:
                self._run_requested.clear()
                self._replace_snapshot(
                    state="failed", error=str(error), phase=None, completed=0, total=0
                )
                return
            self._run_requested.set()
        if self._downstream_work is not None:
            self._downstream_work.resume()

    def request_automatic_run(self) -> None:
        finished_at = self._last_finished_at
        if finished_at is not None and (
            (datetime.now(UTC) - finished_at).total_seconds()
            < self._current_settings().search.interval_minutes * 60
        ):
            return
        self.request_run()

    def cancel_run(self) -> None:
        snapshot = self.snapshot()
        if not snapshot.enabled:
            return
        self._run_requested.clear()
        with self._state_lock:
            self._active_run_cancelled.set()
            self._state_store.save(
                False, self.snapshot().last_success_at, self._last_successful_city
            )
            self._replace_snapshot(paused=False, state="cancelled", phase=None)
        if self._downstream_work is not None:
            self._downstream_work.cancel()
        if self._active_run is not None:
            self._request_active_cancel()

    def pause(self) -> None:
        snapshot = self.snapshot()
        if not snapshot.enabled:
            return
        self._run_requested.clear()
        with self._state_lock:
            self._active_run_cancelled.set()
            self._state_store.save(
                True, self.snapshot().last_success_at, self._last_successful_city
            )
            self._replace_snapshot(paused=True, state="paused")
        if self._downstream_work is not None:
            self._downstream_work.pause()
        if self._active_run is not None:
            self._request_active_cancel()

    def resume(self) -> None:
        snapshot = self.snapshot()
        if not snapshot.enabled:
            return
        with self._state_lock:
            self._state_store.save(
                False, self.snapshot().last_success_at, self._last_successful_city
            )
            self._replace_snapshot(
                paused=False,
                state="ready" if snapshot.connected else "waiting",
                error=None,
            )
        if self._downstream_work is not None:
            self._downstream_work.resume()

    def update_search_settings(self, search: SearchSettings) -> None:
        """Serialize owner updates with run fixation; affect subsequent runs."""
        with self._settings_lock:
            self._settings = replace(self._settings, search=search)

    def pairing_code(self) -> str:
        return self._pairing_store.load_or_create().get_secret_value()

    def snapshot(self) -> CollectorRuntimeSnapshot:
        with self._snapshot_lock:
            return self._snapshot

    def record_scheduler_error(self, error: Exception) -> None:
        LOGGER.error("Chrome collection scheduler failed: %s", error)
        self._replace_snapshot(state="failed", error=str(error))

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._supervise())
        except Exception as error:  # Thread boundary retains an actionable state for the UI.
            LOGGER.exception("Chrome collector runtime failed")
            self._replace_snapshot(state="failed", connected=False, error=str(error))

    async def _supervise(self) -> None:
        self._loop = asyncio.get_running_loop()
        settings = self._current_settings()
        connection = initialize_database(settings.storage.database_path)
        self._discovery = SQLiteCollectorDiscoveryRepository(connection)
        repository = SQLiteListingRepository(connection)
        assets = resolve_runtime_paths()
        market_repository = SQLiteMarketSummaryRepository(connection)
        catalog = load_hardware_catalog(assets.hardware_catalog)
        policy = load_deal_policy(assets.deal_policy)
        market_observer = ObserveMarketSummary(
            market_repository,
            catalog,
            load_knowledge_base(assets.knowledge_base),
        )
        coordinator = CollectorRunCoordinator(
            repository,
            IngestOlxListing(repository),
            self._observation_recorded,
            allowed_cities=settings.search.cities,
            minimum_price=settings.search.minimum_price,
            maximum_price=settings.search.maximum_price,
            market_observer=market_observer,
            summary_planner=PlanSummaryDetails(
                market_repository,
                QuickSaleMarketEstimator(policy, catalog),
                SummaryPreRanker(policy),
            ),
        )

        async def handle(message: ClientMessage) -> ServerMessage | None:
            return coordinator.handle(message)

        server = ChromeCollectorLoopbackServer(
            settings.chrome_collector,
            self._pairing_store,
            handle,
        )
        service = ChromeCollectorRunService(server, coordinator)
        self._service = service
        await service.start()
        try:
            while not self._stop_requested.is_set():
                self._observe_active_run(server)
                snapshot = self.snapshot()
                if self._active_run is not None:
                    progress = coordinator.snapshot()
                    self._replace_snapshot(
                        state="paused" if snapshot.paused else "running",
                        connected=server.connected,
                        phase=progress.phase,
                        completed=progress.completed,
                        total=progress.total,
                        detail_count=progress.detail_count,
                        planned_count=progress.planned_count,
                        processed_count=progress.processed_count,
                        exhaustion_reason=progress.exhaustion_reason,
                        search_pages_scanned=progress.search_pages_scanned,
                        detail_attempt_count=progress.detail_attempt_count,
                        detail_accepted_count=progress.detail_accepted_count,
                        detail_skipped_count=progress.detail_skipped_count,
                        target_processed_count=progress.target_processed_count,
                    )
                    await asyncio.sleep(0.1)
                    continue

                restored_connection = server.connected and not snapshot.connected
                if snapshot.paused:
                    state = "paused"
                elif restored_connection and snapshot.state == "failed":
                    state = "ready"
                elif snapshot.state in {"succeeded", "failed", "cancelled"}:
                    state = snapshot.state
                else:
                    state = "ready" if server.connected else "waiting"
                self._replace_snapshot(
                    state=state,
                    connected=server.connected,
                    error=None if restored_connection and state == "ready" else _UNSET,
                )
                snapshot = self.snapshot()
                if self._run_requested.is_set() and server.connected and not snapshot.paused:
                    self._run_requested.clear()
                    self._start_run(service, coordinator)
                await asyncio.sleep(0.1)
        finally:
            if self._active_run is not None:
                self._active_run.cancel()
                await asyncio.gather(self._active_run, return_exceptions=True)
                self._active_run = None
            self._active_run_city = None
            await service.stop()
            connection.close()
            self._service = None
            self._loop = None

    def _start_run(
        self,
        service: ChromeCollectorRunService,
        coordinator: CollectorRunCoordinator,
    ) -> None:
        """Fix all run inputs before an owner update can replace the settings."""
        with self._settings_lock, self._state_lock:
            if self.snapshot().paused or self._stop_requested.is_set():
                return
            settings = self._settings
            try:
                city, searches = self._prepare_search(settings)
            except ConfigurationError as error:
                self._replace_snapshot(
                    state="failed", error=str(error), phase=None, completed=0, total=0
                )
                return
            coordinator.update_filters(
                allowed_cities=(city,),
                minimum_price=settings.search.minimum_price,
                maximum_price=settings.search.maximum_price,
            )
            self._run_requested.clear()
            self._active_run_city = city
            self._active_search_url = searches[0].url
            self._active_run_cancelled.clear()
            self._replace_snapshot(
                state="running", connected=True, error=None, phase=None, completed=0, total=0
            )
            self._active_run = asyncio.create_task(
                service.run_once(
                    searches,
                    run_timeout_seconds=settings.chrome_collector.run_timeout_seconds,
                    max_detail_pages=min(100, max(10, settings.chrome_collector.max_detail_pages)),
                    navigation_timeout_ms=settings.chrome_collector.navigation_timeout_ms,
                    minimum_delay_ms=settings.chrome_collector.minimum_delay_ms,
                    backfill_start_page=(
                        self._discovery.start_page(normalize_city(city), searches[0].url)
                        if self._discovery is not None
                        else 2
                    ),
                )
            )

    def _observe_active_run(self, server: ChromeCollectorLoopbackServer) -> None:
        task = self._active_run
        if task is None or not task.done():
            return
        self._active_run = None
        self._last_finished_at = datetime.now(UTC)
        city = self._active_run_city
        self._active_run_city = None
        try:
            result = task.result()
        except asyncio.CancelledError:
            self._replace_snapshot(
                state="cancelled",
                connected=server.connected,
                error=None,
            )
            return
        except Exception as error:
            LOGGER.warning("Chrome collection run failed: %s", error)
            self._replace_snapshot(
                state="failed",
                connected=server.connected,
                error=str(error),
            )
            return
        if result.state == "completed":
            completed_at = datetime.now(UTC)
            with self._state_lock:
                if self._active_run_cancelled.is_set():
                    self._replace_snapshot(
                        state="cancelled", connected=server.connected, error=None
                    )
                    return
                if city is None:
                    self._replace_snapshot(state="failed", error="Collector run city is missing")
                    return
                try:
                    if self._discovery is not None and self._active_search_url is not None:
                        self._discovery.complete(
                            normalize_city(city), self._active_search_url, result.next_backfill_page
                        )
                    self._state_store.save(
                        self.snapshot().paused, completed_at, normalize_city(city)
                    )
                except PersistenceError as error:
                    self._replace_snapshot(state="failed", error=str(error))
                    return
                self._last_successful_city = normalize_city(city)
                self._replace_snapshot(
                    state="succeeded",
                    connected=server.connected,
                    last_success_at=completed_at,
                    error=None,
                    phase=result.phase,
                    completed=result.completed,
                    total=result.total,
                    detail_count=result.detail_count,
                    planned_count=result.planned_count,
                    processed_count=result.processed_count,
                    exhaustion_reason=result.exhaustion_reason,
                    search_pages_scanned=result.search_pages_scanned,
                    detail_attempt_count=result.detail_attempt_count,
                    detail_accepted_count=result.detail_accepted_count,
                    detail_skipped_count=result.detail_skipped_count,
                    target_processed_count=result.target_processed_count,
                )
            if self._run_completed is not None:
                try:
                    self._run_completed()
                except Exception:
                    LOGGER.exception("Collector completion could not request deal evaluation")
        else:
            self._replace_snapshot(
                state=result.state,
                connected=server.connected,
                error=result.error_detail,
                phase=result.phase,
                completed=result.completed,
                total=result.total,
                detail_count=result.detail_count,
                planned_count=result.planned_count,
                processed_count=result.processed_count,
                exhaustion_reason=result.exhaustion_reason,
                search_pages_scanned=result.search_pages_scanned,
                detail_attempt_count=result.detail_attempt_count,
                detail_accepted_count=result.detail_accepted_count,
                detail_skipped_count=result.detail_skipped_count,
                target_processed_count=result.target_processed_count,
            )

    def _request_active_cancel(self) -> None:
        loop = self._loop
        service = self._service
        if loop is None or service is None:
            return
        future = asyncio.run_coroutine_threadsafe(service.cancel(), loop)

        def consume_cancel_result(done: Future[None]) -> None:
            try:
                done.result()
            except Exception as error:
                LOGGER.debug("Collector cancel acknowledgement failed: %s", error)

        future.add_done_callback(consume_cancel_result)

    def _searches(self) -> tuple[SearchDefinition, ...]:
        with self._settings_lock, self._state_lock:
            return self._prepare_search(self._settings)[1]

    def _prepare_search(
        self, settings: ApplicationSettings
    ) -> tuple[str, tuple[SearchDefinition, ...]]:
        city = _select_city(settings.search.cities, self._last_successful_city)
        marketplace_city = resolve_marketplace_city(city)
        slug = marketplace_city.olx_slug
        category_url = urljoin(
            f"{settings.olx.base_url}/",
            settings.olx.laptop_category_path,
        )
        query = {"search[order]": "created_at:desc", "search[private_business]": "private"}
        if settings.search.minimum_price is not None:
            query["search[filter_float_price:from]"] = str(settings.search.minimum_price)
        if settings.search.maximum_price is not None:
            query["search[filter_float_price:to]"] = str(settings.search.maximum_price)
        suffix = f"?{urlencode(query)}"
        return city, (
            SearchDefinition(
                search_id=f"notebooks-{marketplace_city.key}",
                url=f"{category_url}{slug}/{suffix}",
            ),
        )

    def _current_settings(self) -> ApplicationSettings:
        with self._settings_lock:
            return self._settings

    def _replace_snapshot(
        self,
        *,
        state: str | None = None,
        paused: bool | None = None,
        connected: bool | None = None,
        last_success_at: datetime | None | object = _UNSET,
        error: str | None | object = _UNSET,
        phase: str | None | object = _UNSET,
        completed: int | None = None,
        total: int | None = None,
        detail_count: int | None = None,
        planned_count: int | None = None,
        processed_count: int | None = None,
        search_pages_scanned: int | None = None,
        detail_attempt_count: int | None = None,
        detail_accepted_count: int | None = None,
        detail_skipped_count: int | None = None,
        target_processed_count: int | None = None,
        exhaustion_reason: ExhaustionReason | None | object = _UNSET,
    ) -> None:
        with self._snapshot_lock:
            current = self._snapshot
            # Reset all retained counters together before a fresh run/preflight failure.
            reset_counts = completed == 0 and total == 0
            self._snapshot = CollectorRuntimeSnapshot(
                state=current.state if state is None else state,
                enabled=current.enabled,
                paused=current.paused if paused is None else paused,
                connected=current.connected if connected is None else connected,
                last_success_at=(
                    current.last_success_at
                    if last_success_at is _UNSET
                    else cast(datetime | None, last_success_at)
                ),
                error=current.error if error is _UNSET else cast(str | None, error),
                phase=current.phase if phase is _UNSET else cast(str | None, phase),
                completed=current.completed if completed is None else completed,
                total=current.total if total is None else total,
                detail_count=(
                    detail_count
                    if detail_count is not None
                    else 0
                    if reset_counts
                    else current.detail_count
                ),
                planned_count=(
                    planned_count
                    if planned_count is not None
                    else 0
                    if reset_counts
                    else current.planned_count
                ),
                processed_count=(
                    processed_count
                    if processed_count is not None
                    else 0
                    if reset_counts
                    else current.processed_count
                ),
                search_pages_scanned=(
                    search_pages_scanned
                    if search_pages_scanned is not None
                    else 0
                    if reset_counts
                    else current.search_pages_scanned
                ),
                detail_attempt_count=(
                    detail_attempt_count
                    if detail_attempt_count is not None
                    else 0
                    if reset_counts
                    else current.detail_attempt_count
                ),
                detail_accepted_count=(
                    detail_accepted_count
                    if detail_accepted_count is not None
                    else 0
                    if reset_counts
                    else current.detail_accepted_count
                ),
                detail_skipped_count=(
                    detail_skipped_count
                    if detail_skipped_count is not None
                    else 0
                    if reset_counts
                    else current.detail_skipped_count
                ),
                target_processed_count=(
                    target_processed_count
                    if target_processed_count is not None
                    else 0
                    if reset_counts
                    else current.target_processed_count
                ),
                exhaustion_reason=(
                    None
                    if reset_counts
                    else current.exhaustion_reason
                    if exhaustion_reason is _UNSET
                    else cast(ExhaustionReason | None, exhaustion_reason)
                ),
            )


class _RuntimeStateStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = Lock()

    def load(self) -> tuple[bool, datetime | None, str | None]:
        if not self._path.exists():
            return False, None, None
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
            paused = payload.get("paused", False)
            raw_success = payload.get("last_success_at")
            city = payload.get("last_successful_city")
            if city is not None and not isinstance(city, str):
                raise ValueError("invalid successful city")
            if not isinstance(paused, bool):
                raise ValueError("invalid pause state")
            last_success = None if raw_success is None else datetime.fromisoformat(raw_success)
            if last_success is not None and last_success.tzinfo is None:
                raise ValueError("invalid success timestamp")
            return paused, last_success, None if city is None else normalize_city(city)
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as error:
            raise PersistenceError("Chrome collector runtime state is invalid") from error

    def save(
        self, paused: bool, last_success_at: datetime | None, last_successful_city: str | None
    ) -> None:
        payload = {
            "paused": paused,
            "last_success_at": None if last_success_at is None else last_success_at.isoformat(),
            "last_successful_city": last_successful_city,
        }
        temporary = self._path.with_suffix(".tmp")
        with self._lock:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                temporary.write_text(json.dumps(payload), encoding="utf-8")
                os.replace(temporary, self._path)
            except OSError as error:
                if temporary.exists():
                    temporary.unlink()
                raise PersistenceError("Cannot persist Chrome collector runtime state") from error

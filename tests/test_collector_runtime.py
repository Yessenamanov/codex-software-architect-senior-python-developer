import asyncio
import json
import socket
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest

from ai_laptop_hunter.application.collector_run import (
    CollectorRunCoordinator,
    CollectorRunSnapshot,
    RunState,
)
from ai_laptop_hunter.application.collector_runtime import (
    ChromeCollectorRuntime,
    _RuntimeStateStore,
    _select_city,
)
from ai_laptop_hunter.application.collector_service import ChromeCollectorRunService
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.config.models import ApplicationSettings
from ai_laptop_hunter.domain.errors import ConfigurationError, PersistenceError
from ai_laptop_hunter.infrastructure.collector.loopback import ChromeCollectorLoopbackServer
from ai_laptop_hunter.infrastructure.collector.protocol import SearchDefinition


class _DownstreamWork:
    def __init__(self) -> None:
        self.events: list[str] = []

    def pause(self) -> None:
        self.events.append("pause")

    def resume(self) -> None:
        self.events.append("resume")

    def cancel(self) -> None:
        self.events.append("cancel")


def test_runtime_starts_waits_and_persists_pause_state(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        olx=replace(base.olx, enabled=True),
        chrome_collector=replace(
            base.chrome_collector,
            enabled=True,
            port=_unused_tcp_port(),
            allowed_extension_ids=("a" * 32,),
        ),
    )
    runtime = ChromeCollectorRuntime(settings, tmp_path)
    runtime.start()
    try:
        _wait_for_state(runtime, "waiting")
        runtime.pause()
        _wait_for_state(runtime, "paused")
    finally:
        runtime.stop()

    restored = ChromeCollectorRuntime(settings, tmp_path)
    assert restored.snapshot().paused is True


def test_runtime_remains_inert_when_collection_is_explicitly_disabled(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(base, olx=replace(base.olx, enabled=False))
    runtime = ChromeCollectorRuntime(settings, tmp_path)

    runtime.start()
    runtime.request_run()

    assert runtime.snapshot().enabled is False
    assert runtime.snapshot().state == "disabled"
    assert runtime.snapshot().phase is None
    assert runtime.snapshot().completed == 0
    assert runtime.snapshot().total == 0
    runtime.stop()


def test_fresh_install_can_request_collection_without_approval(tmp_path: Path) -> None:
    settings = load_settings(Path("config/default.toml"), data_root=tmp_path)
    runtime = ChromeCollectorRuntime(settings, tmp_path)
    assert runtime.snapshot().enabled
    assert runtime.snapshot().error is None
    runtime.request_run()
    assert runtime._run_requested.is_set()


def test_pause_resume_and_cancel_control_downstream_without_duplicate_run(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        olx=replace(base.olx, enabled=True),
        chrome_collector=replace(base.chrome_collector, enabled=True),
    )
    work = _DownstreamWork()
    runtime = ChromeCollectorRuntime(settings, tmp_path, downstream_work=work)
    runtime._replace_snapshot(state="running", connected=True)
    runtime._run_requested.set()

    runtime.pause()
    assert runtime.snapshot().paused is True
    assert not runtime._run_requested.is_set()

    runtime.resume()
    assert runtime.snapshot().paused is False
    assert runtime.snapshot().state == "ready"
    assert not runtime._run_requested.is_set()

    runtime._replace_snapshot(state="running")
    runtime.cancel_run()
    assert runtime.snapshot().state == "cancelled"
    assert not runtime._run_requested.is_set()
    assert work.events == ["pause", "resume", "cancel"]


def test_cancel_while_paused_clears_queued_run(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        olx=replace(base.olx, enabled=True),
        chrome_collector=replace(base.chrome_collector, enabled=True),
    )
    runtime = ChromeCollectorRuntime(settings, tmp_path)
    runtime.request_run()
    assert runtime._run_requested.is_set()

    runtime.pause()
    runtime.cancel_run()

    assert runtime.snapshot().state == "cancelled"
    assert runtime.snapshot().paused is False
    assert not runtime._run_requested.is_set()


def test_request_during_active_run_drops_automatic_triggers(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        olx=replace(base.olx, enabled=True),
        chrome_collector=replace(base.chrome_collector, enabled=True),
    )
    work = _DownstreamWork()
    runtime = ChromeCollectorRuntime(settings, tmp_path, downstream_work=work)
    runtime._replace_snapshot(state="running", connected=True)

    runtime.request_run()
    runtime.request_run()

    assert not runtime._run_requested.is_set()
    assert work.events == []


def test_searches_push_category_city_price_and_newest_sort_to_olx(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        search=replace(
            base.search,
            cities=("Экибастуз", "Астана"),
            minimum_price=50_000,
            maximum_price=300_000,
        ),
    )

    searches = ChromeCollectorRuntime(settings, tmp_path)._searches()

    assert [search.search_id for search in searches] == ["notebooks-ekibastuz"]
    assert all("/noutbuki/" in search.url for search in searches)
    assert searches[0].url.startswith(
        "https://www.olx.kz/elektronika/noutbuki-i-aksesuary/noutbuki/ekibastuz/"
    )
    assert "search%5Border%5D=created_at%3Adesc" in searches[0].url
    assert "search%5Bfilter_float_price%3Afrom%5D=50000" in searches[0].url
    assert "search%5Bfilter_float_price%3Ato%5D=300000" in searches[0].url


def test_runtime_search_settings_update_applies_without_restart(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    runtime = ChromeCollectorRuntime(base, tmp_path)
    runtime.update_search_settings(
        replace(
            base.search,
            cities=("Павлодар",),
            minimum_price=70_000,
            maximum_price=250_000,
        )
    )

    search = runtime._searches()[0]

    assert search.search_id == "notebooks-pavlodar"
    assert "/pavlodar/" in search.url
    assert "filter_float_price%3Afrom%5D=70000" in search.url
    assert "filter_float_price%3Ato%5D=250000" in search.url


def test_empty_cities_reject_search_and_one_sided_price_range_is_preserved(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    minimum_only = replace(base, search=replace(base.search, cities=(), minimum_price=75_000))
    runtime = ChromeCollectorRuntime(minimum_only, tmp_path)
    with pytest.raises(ConfigurationError, match="город"):
        runtime._searches()
    runtime.update_search_settings(replace(minimum_only.search, cities=("Экибастуз",)))
    url = runtime._searches()[0].url
    assert "/noutbuki/ekibastuz/?" in url
    assert "filter_float_price%3Afrom%5D=75000" in url
    assert "filter_float_price%3Ato" not in url


def test_invalid_runtime_state_is_reported_without_blocking_application_start(
    tmp_path: Path,
) -> None:
    state_path = tmp_path / "collector" / "state.json"
    state_path.parent.mkdir(parents=True)
    state_path.write_text("not-json", encoding="utf-8")
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    settings = replace(
        base,
        olx=replace(base.olx, enabled=True),
        chrome_collector=replace(
            base.chrome_collector,
            enabled=True,
            allowed_extension_ids=("a" * 32,),
        ),
    )

    runtime = ChromeCollectorRuntime(settings, tmp_path)

    assert runtime.snapshot().state == "starting"
    assert runtime.snapshot().paused is False
    assert runtime.snapshot().error == "Chrome collector runtime state is invalid"


def _wait_for_state(runtime: ChromeCollectorRuntime, expected: str) -> None:
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if runtime.snapshot().state == expected:
            return
        time.sleep(0.02)
    raise AssertionError(f"Runtime did not reach state: {expected}")


def test_successful_run_requests_evaluation_refresh(tmp_path: Path) -> None:
    settings = load_settings(Path("config/default.toml"), data_root=tmp_path)
    requested: list[str] = []
    runtime = ChromeCollectorRuntime(
        settings, tmp_path, run_completed=lambda: requested.append("refresh")
    )
    server = cast(ChromeCollectorLoopbackServer, Mock(connected=True))

    async def observe(state: str) -> None:
        result = CollectorRunSnapshot("run", cast(RunState, state), None, 0, 0, None, None, None)
        task = asyncio.create_task(asyncio.sleep(0, result=result))
        await task
        runtime._active_run = task
        runtime._active_run_city = "Экибастуз"
        runtime._observe_active_run(server)

    asyncio.run(observe("completed"))
    asyncio.run(observe("cancelled"))

    assert requested == ["refresh"]


@pytest.mark.parametrize("changed_count", [0, 4])
@pytest.mark.parametrize("state", ["completed", "failed", "cancelled"])
def test_terminal_runtime_retains_read_and_changed_counters(
    tmp_path: Path, changed_count: int, state: str,
) -> None:
    runtime = ChromeCollectorRuntime(
        _enabled_settings(tmp_path, ("Экибастуз",)), tmp_path,
    )

    async def observe() -> None:
        result = CollectorRunSnapshot(
            "run", cast(RunState, state), "detail", changed_count, 10,
            "target_reached" if state == "completed" else None,
            None, "failure" if state == "failed" else None,
            detail_count=10, planned_count=10, processed_count=changed_count,
        )
        task = asyncio.create_task(asyncio.sleep(0, result=result))
        await task
        runtime._active_run = task
        runtime._active_run_city = "Экибастуз"
        runtime._observe_active_run(cast(ChromeCollectorLoopbackServer, Mock(connected=True)))

    asyncio.run(observe())
    snapshot = runtime.snapshot()
    assert snapshot.state == ("succeeded" if state == "completed" else state)
    assert snapshot.detail_count == snapshot.planned_count == 10
    assert snapshot.processed_count == changed_count
    assert snapshot.exhaustion_reason == ("target_reached" if state == "completed" else None)

    async def start_again() -> None:
        service = Mock(spec=ChromeCollectorRunService)
        service.run_once = AsyncMock(return_value=CollectorRunSnapshot(
            "next", "completed", None, 0, 10, "results_exhausted", None, None,
        ))
        runtime._start_run(service, Mock(spec=CollectorRunCoordinator))
        fresh = runtime.snapshot()
        assert fresh.detail_count == fresh.planned_count == fresh.processed_count == 0
        assert fresh.exhaustion_reason is None
        assert runtime._active_run is not None
        await runtime._active_run
        runtime._observe_active_run(cast(ChromeCollectorLoopbackServer, Mock(connected=True)))
        assert runtime.snapshot().detail_count == 0

    asyncio.run(start_again())


def test_preflight_failure_resets_previous_run_counters(tmp_path: Path) -> None:
    runtime = ChromeCollectorRuntime(_enabled_settings(tmp_path, ()), tmp_path)
    runtime._replace_snapshot(
        state="succeeded", completed=4, total=10,
        detail_count=10, planned_count=10, processed_count=4, exhaustion_reason="target_reached",
    )
    service = Mock(spec=ChromeCollectorRunService)
    runtime._start_run(service, Mock(spec=CollectorRunCoordinator))
    snapshot = runtime.snapshot()
    assert snapshot.state == "failed"
    assert snapshot.detail_count == snapshot.planned_count == snapshot.processed_count == 0
    assert snapshot.exhaustion_reason is None
    service.run_once.assert_not_called()


def _enabled_settings(tmp_path: Path, cities: tuple[str, ...]) -> ApplicationSettings:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    return replace(
        base,
        olx=replace(base.olx, enabled=True),
        chrome_collector=replace(base.chrome_collector, enabled=True),
        search=replace(base.search, cities=cities),
    )


async def _finish_run(
    runtime: ChromeCollectorRuntime,
    state: RunState = "completed",
    error: BaseException | None = None,
) -> tuple[SearchDefinition, ...]:
    service = Mock(spec=ChromeCollectorRunService)
    service.run_once = AsyncMock(
        return_value=CollectorRunSnapshot("run", state, None, 0, 0, None, None, None),
        side_effect=error,
    )
    settings = runtime._current_settings()
    runtime._start_run(service, Mock(spec=CollectorRunCoordinator))
    assert runtime._active_run is not None
    await asyncio.gather(runtime._active_run, return_exceptions=True)
    runtime._observe_active_run(cast(ChromeCollectorLoopbackServer, Mock(connected=True)))
    service.run_once.assert_awaited_once()
    assert service.run_once.call_args.kwargs == {
        "run_timeout_seconds": settings.chrome_collector.run_timeout_seconds,
        "max_detail_pages": settings.chrome_collector.max_detail_pages,
        "navigation_timeout_ms": settings.chrome_collector.navigation_timeout_ms,
        "minimum_delay_ms": settings.chrome_collector.minimum_delay_ms,
        "backfill_start_page": 2,
    }
    return cast(tuple[SearchDefinition, ...], service.run_once.call_args.args[0])


@pytest.mark.parametrize(
    ("cities", "expected"),
    [
        (("Экибастуз",), ["ekibastuz"] * 4),
        (("Экибастуз", "Павлодар", "Астана"), ["ekibastuz", "pavlodar", "astana", "ekibastuz"]),
    ],
)
def test_successful_zero_result_runs_rotate_one_search_in_owner_order(
    tmp_path: Path, cities: tuple[str, ...], expected: list[str]
) -> None:
    runtime = ChromeCollectorRuntime(_enabled_settings(tmp_path, cities), tmp_path)
    for slug in expected:
        searches = asyncio.run(_finish_run(runtime))
        assert len(searches) == 1
        assert searches[0].search_id == f"notebooks-{slug}"
        assert f"/noutbuki/{slug}/?" in searches[0].url
        assert runtime.snapshot().state == "succeeded"
        assert runtime.snapshot().completed == 0
        assert runtime._active_run_city is None


@pytest.mark.parametrize("state", ["failed", "cancelled"])
def test_failed_or_cancelled_result_does_not_advance(tmp_path: Path, state: RunState) -> None:
    runtime = ChromeCollectorRuntime(
        _enabled_settings(tmp_path, ("Экибастуз", "Павлодар", "Астана")), tmp_path
    )
    asyncio.run(_finish_run(runtime))
    state_path = tmp_path / "collector" / "state.json"
    previous = state_path.read_bytes()
    for _ in range(2):
        searches = asyncio.run(_finish_run(runtime, state))
        assert searches[0].search_id == "notebooks-pavlodar"
        assert runtime.snapshot().state == state
        assert state_path.read_bytes() == previous
    assert runtime._searches()[0].search_id == "notebooks-pavlodar"


@pytest.mark.parametrize("error", [ConnectionError("disconnected"), asyncio.CancelledError()])
def test_exception_or_task_cancellation_does_not_advance(
    tmp_path: Path, error: BaseException
) -> None:
    runtime = ChromeCollectorRuntime(_enabled_settings(tmp_path, ("Экибастуз", "Астана")), tmp_path)
    asyncio.run(_finish_run(runtime, error=error))
    assert runtime.snapshot().state in {"failed", "cancelled"}
    assert not (tmp_path / "collector" / "state.json").exists()
    assert runtime._searches()[0].search_id == "notebooks-ekibastuz"


def test_restart_and_pause_resume_cancel_preserve_rotation(tmp_path: Path) -> None:
    settings = _enabled_settings(tmp_path, ("Экибастуз", "Павлодар", "Астана"))
    runtime = ChromeCollectorRuntime(settings, tmp_path)
    asyncio.run(_finish_run(runtime))
    for action in (runtime.pause, runtime.resume, runtime.cancel_run):
        action()
        restored = ChromeCollectorRuntime(settings, tmp_path)
        assert restored._searches()[0].search_id == "notebooks-pavlodar"
        assert restored.snapshot().last_success_at == runtime.snapshot().last_success_at
    asyncio.run(_finish_run(restored))
    assert ChromeCollectorRuntime(settings, tmp_path)._searches()[0].search_id == "notebooks-astana"


@pytest.mark.parametrize(
    ("cities", "last_city", "expected"),
    [
        (("Павлодар", "Астана"), "Экибастуз", "Павлодар"),
        (("Астана", "Экибастуз", "Павлодар"), "Экибастуз", "Павлодар"),
        (("Экибастуз", "Павлодар", "Астана"), "Павлодар", "Астана"),
        (("Экибастуз", "Астана"), "  ЭКИБАСТУЗ  ", "Астана"),
        (("  Экибастуз  ",), "ЭКИБАСТУЗ", "Экибастуз"),
        (("Экибастуз", "Астана"), None, "Экибастуз"),
    ],
)
def test_city_selection_uses_current_enabled_values_and_order(
    cities: tuple[str, ...], last_city: str | None, expected: str
) -> None:
    assert _select_city(cities, last_city) == expected


def test_settings_removal_reorder_and_addition_apply_between_runs(tmp_path: Path) -> None:
    settings = _enabled_settings(tmp_path, ("Экибастуз", "Павлодар"))
    runtime = ChromeCollectorRuntime(settings, tmp_path)
    asyncio.run(_finish_run(runtime))
    runtime.update_search_settings(replace(settings.search, cities=("Астана", "Павлодар")))
    assert asyncio.run(_finish_run(runtime))[0].search_id == "notebooks-astana"
    runtime.update_search_settings(
        replace(settings.search, cities=("Павлодар", "Экибастуз", "Астана"))
    )
    assert asyncio.run(_finish_run(runtime))[0].search_id == "notebooks-pavlodar"
    runtime.update_search_settings(
        replace(settings.search, cities=("Павлодар", "Алматы", "Экибастуз", "Астана"))
    )
    assert asyncio.run(_finish_run(runtime))[0].search_id == "notebooks-almaty"


def test_settings_changed_during_run_do_not_change_persisted_run_city(tmp_path: Path) -> None:
    settings = _enabled_settings(tmp_path, ("Экибастуз", "Павлодар"))
    settings = replace(
        settings, search=replace(settings.search, minimum_price=50_000, maximum_price=200_000)
    )
    updated_search = replace(
        settings.search, cities=("Астана", "Алматы"), minimum_price=70_000, maximum_price=250_000
    )
    runtime = ChromeCollectorRuntime(settings, tmp_path)

    async def exercise() -> None:
        service = Mock(spec=ChromeCollectorRunService)
        service.run_once = AsyncMock(
            return_value=CollectorRunSnapshot("run", "completed", None, 0, 0, None, None, None)
        )
        coordinator = Mock(spec=CollectorRunCoordinator)
        update_started = Event()
        update_finished = Event()
        update_errors: list[BaseException] = []

        def update_owner_settings() -> None:
            try:
                if runtime._settings_lock.acquire(blocking=False):
                    runtime._settings_lock.release()
                    raise AssertionError("Run fixation did not hold the settings lock")
                update_started.set()
                runtime.update_search_settings(updated_search)
            except BaseException as error:
                update_errors.append(error)
            finally:
                update_started.set()
                update_finished.set()

        updater = Thread(target=update_owner_settings, daemon=True)

        def begin_update_during_fixation(**_filters: object) -> None:
            updater.start()
            assert update_started.wait(2)
            # The settings lock is held until the active city and task are fixed.
            assert not update_finished.is_set()

        coordinator.update_filters.side_effect = begin_update_during_fixation
        runtime._start_run(service, coordinator)
        updater.join(2)
        assert not updater.is_alive(), "Owner update deadlocked after run fixation"
        assert update_finished.is_set()
        assert not update_errors
        assert runtime._active_run_city == "Экибастуз"
        assert runtime._active_run is not None
        await runtime._active_run
        runtime._observe_active_run(cast(ChromeCollectorLoopbackServer, Mock(connected=True)))
        coordinator.update_filters.assert_called_once_with(
            allowed_cities=("Экибастуз",),
            minimum_price=settings.search.minimum_price,
            maximum_price=settings.search.maximum_price,
        )
        search = service.run_once.call_args.args[0][0]
        assert search.search_id == "notebooks-ekibastuz"
        assert "filter_float_price%3Afrom%5D=50000" in search.url
        assert "filter_float_price%3Ato%5D=200000" in search.url
        assert service.run_once.call_args.kwargs == {
            "run_timeout_seconds": settings.chrome_collector.run_timeout_seconds,
            "max_detail_pages": settings.chrome_collector.max_detail_pages,
            "navigation_timeout_ms": settings.chrome_collector.navigation_timeout_ms,
            "minimum_delay_ms": settings.chrome_collector.minimum_delay_ms,
        "backfill_start_page": 2,
        }

    asyncio.run(exercise())
    payload = json.loads((tmp_path / "collector" / "state.json").read_text(encoding="utf-8"))
    assert payload["last_successful_city"] == "ekibastuz"
    assert runtime._searches()[0].search_id == "notebooks-astana"
    next_search = asyncio.run(_finish_run(runtime))[0]
    assert next_search.search_id == "notebooks-astana"
    assert "filter_float_price%3Afrom%5D=70000" in next_search.url
    assert "filter_float_price%3Ato%5D=250000" in next_search.url


@pytest.mark.parametrize("action", ["cancel_run", "pause", "stop"])
def test_cancel_pause_or_shutdown_before_completion_observation_does_not_advance(
    tmp_path: Path, action: str
) -> None:
    settings = _enabled_settings(tmp_path, ("Экибастуз", "Астана"))
    runtime = ChromeCollectorRuntime(settings, tmp_path)

    async def exercise() -> None:
        service = Mock(spec=ChromeCollectorRunService)
        service.run_once = AsyncMock(
            return_value=CollectorRunSnapshot("run", "completed", None, 0, 0, None, None, None)
        )
        runtime._start_run(service, Mock(spec=CollectorRunCoordinator))
        assert runtime._active_run is not None
        await runtime._active_run
        getattr(runtime, action)()
        runtime._observe_active_run(cast(ChromeCollectorLoopbackServer, Mock(connected=True)))

    asyncio.run(exercise())
    assert runtime._last_successful_city is None
    assert runtime.snapshot().last_success_at is None
    assert runtime._searches()[0].search_id == "notebooks-ekibastuz"
    restored = ChromeCollectorRuntime(settings, tmp_path)
    assert restored._searches()[0].search_id == "notebooks-ekibastuz"


@pytest.mark.parametrize("cities", [(), ("!!!",)])
def test_invalid_city_configuration_never_calls_collection_service(
    tmp_path: Path, cities: tuple[str, ...]
) -> None:
    settings = _enabled_settings(tmp_path, cities)
    runtime = ChromeCollectorRuntime(settings, tmp_path)
    service = Mock(spec=ChromeCollectorRunService)
    coordinator = Mock(spec=CollectorRunCoordinator)
    runtime._start_run(service, coordinator)
    snapshot = runtime.snapshot()
    assert snapshot.state == "failed"
    assert snapshot.error is not None
    assert "город" in snapshot.error.lower()
    assert runtime._active_run is None
    assert runtime._active_run_city is None
    service.run_once.assert_not_called()
    coordinator.update_filters.assert_not_called()
    assert not (tmp_path / "collector" / "state.json").exists()


def test_zero_cities_fail_immediately_without_connected_chrome(tmp_path: Path) -> None:
    work = _DownstreamWork()
    runtime = ChromeCollectorRuntime(
        _enabled_settings(tmp_path, ()), tmp_path, downstream_work=work
    )
    runtime.request_run()
    snapshot = runtime.snapshot()
    assert snapshot.state == "failed"
    assert snapshot.connected is False
    assert snapshot.error is not None
    assert "город" in snapshot.error.lower()
    assert not runtime._run_requested.is_set()
    assert work.events == []


@pytest.mark.parametrize("city_field", [{}, {"last_successful_city": None}])
def test_legacy_and_null_city_state_load_and_rotate_from_first_city(
    tmp_path: Path, city_field: dict[str, None]
) -> None:
    state_path = tmp_path / "collector" / "state.json"
    state_path.parent.mkdir()
    timestamp = datetime.now(UTC)
    state_path.write_text(
        json.dumps({"paused": False, "last_success_at": timestamp.isoformat(), **city_field}),
        encoding="utf-8",
    )
    settings = _enabled_settings(tmp_path, ("Экибастуз", "Павлодар"))
    runtime = ChromeCollectorRuntime(settings, tmp_path)
    assert runtime.snapshot().error is None
    assert runtime.snapshot().last_success_at == timestamp
    assert runtime._searches()[0].search_id == "notebooks-ekibastuz"
    asyncio.run(_finish_run(runtime))
    restored = ChromeCollectorRuntime(settings, tmp_path)
    assert restored._searches()[0].search_id == "notebooks-pavlodar"


def test_state_replace_failure_is_atomic_and_does_not_advance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _enabled_settings(tmp_path, ("Экибастуз", "Павлодар", "Астана"))
    runtime = ChromeCollectorRuntime(settings, tmp_path)
    asyncio.run(_finish_run(runtime))
    state_path = tmp_path / "collector" / "state.json"
    previous = state_path.read_bytes()

    def fail_replace(source: Path, target: Path) -> None:
        assert source == state_path.with_suffix(".tmp")
        assert target == state_path
        assert json.loads(source.read_text(encoding="utf-8"))["last_successful_city"] == "pavlodar"
        raise OSError("replace failed")

    with monkeypatch.context() as patch:
        patch.setattr("ai_laptop_hunter.application.collector_runtime.os.replace", fail_replace)
        asyncio.run(_finish_run(runtime))
    assert runtime.snapshot().state == "failed"
    assert state_path.read_bytes() == previous
    assert not state_path.with_suffix(".tmp").exists()
    assert runtime._searches()[0].search_id == "notebooks-pavlodar"
    restored = ChromeCollectorRuntime(settings, tmp_path)
    assert restored._searches()[0].search_id == "notebooks-pavlodar"
    asyncio.run(_finish_run(runtime))
    assert runtime._searches()[0].search_id == "notebooks-astana"


def test_invalid_persisted_city_is_rejected(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    state_path.write_text('{"paused": false, "last_successful_city": 42}', encoding="utf-8")
    with pytest.raises(PersistenceError, match="state is invalid"):
        _RuntimeStateStore(state_path).load()


def test_supervisor_reports_zero_cities_without_navigation_and_recovers_after_owner_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _enabled_settings(tmp_path, ())
    server = Mock(connected=True, start=AsyncMock(), stop=AsyncMock())
    monkeypatch.setattr(
        "ai_laptop_hunter.application.collector_runtime.ChromeCollectorLoopbackServer",
        Mock(return_value=server),
    )
    run_once = AsyncMock(
        return_value=CollectorRunSnapshot("run", "completed", None, 0, 0, None, None, None)
    )
    monkeypatch.setattr(ChromeCollectorRunService, "run_once", run_once)
    runtime = ChromeCollectorRuntime(settings, tmp_path)
    runtime.start()
    try:
        _wait_for_state(runtime, "ready")
        runtime.request_run()
        _wait_for_state(runtime, "failed")
        snapshot = runtime.snapshot()
        assert snapshot.error is not None
        assert "город" in snapshot.error.lower()
        run_once.assert_not_called()
        runtime.update_search_settings(replace(settings.search, cities=("Павлодар", "Астана")))
        runtime.request_run()
        _wait_for_state(runtime, "succeeded")
        run_once.assert_awaited_once()
        searches = run_once.call_args.args[0]
        assert len(searches) == 1
        assert searches[0].search_id == "notebooks-pavlodar"
        assert runtime._searches()[0].search_id == "notebooks-astana"
    finally:
        runtime.stop()
    assert runtime._thread is None


@pytest.mark.parametrize("updated_cities", [("Астана",), ()])
def test_owner_update_before_run_fixation_never_uses_stale_supervisor_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, updated_cities: tuple[str, ...]
) -> None:
    settings = _enabled_settings(tmp_path, ("Экибастуз",))
    settings = replace(
        settings, search=replace(settings.search, minimum_price=50_000, maximum_price=200_000)
    )
    updated_search = replace(
        settings.search, cities=updated_cities, minimum_price=70_000, maximum_price=250_000
    )
    store = _RuntimeStateStore(tmp_path / "collector" / "state.json")
    store.save(False, datetime.now(UTC), "Павлодар")
    previous_state = (tmp_path / "collector" / "state.json").read_bytes()
    before_fixation = Event()
    update_finished = Event()
    fixation_finished = Event()
    completion_finished = Event()
    update_errors: list[BaseException] = []
    runtime = ChromeCollectorRuntime(settings, tmp_path, run_completed=completion_finished.set)
    server = Mock(connected=True, start=AsyncMock(), stop=AsyncMock())
    coordinator = Mock(spec=CollectorRunCoordinator)
    monkeypatch.setattr(
        "ai_laptop_hunter.application.collector_runtime.ChromeCollectorLoopbackServer",
        Mock(return_value=server),
    )
    monkeypatch.setattr(
        "ai_laptop_hunter.application.collector_runtime.CollectorRunCoordinator",
        Mock(return_value=coordinator),
    )
    run_once = AsyncMock(
        return_value=CollectorRunSnapshot("run", "completed", None, 0, 0, None, None, None)
    )
    monkeypatch.setattr(ChromeCollectorRunService, "run_once", run_once)
    original_start = cast(Callable[..., None], runtime._start_run)

    def gate_start(
        service: ChromeCollectorRunService,
        run_coordinator: CollectorRunCoordinator,
        *captured_settings: ApplicationSettings,
    ) -> None:
        # Preserve any old supervisor argument to reproduce the original stale window.
        before_fixation.set()
        assert update_finished.wait(2), "Owner update deadlocked before run fixation"
        original_start(service, run_coordinator, *captured_settings)
        fixation_finished.set()

    monkeypatch.setattr(runtime, "_start_run", gate_start)

    def update_owner_settings() -> None:
        try:
            assert before_fixation.wait(2), "Supervisor did not reach run fixation"
            runtime.update_search_settings(updated_search)
        except BaseException as error:
            update_errors.append(error)
        finally:
            update_finished.set()

    updater = Thread(target=update_owner_settings, daemon=True)
    updater.start()
    runtime.start()
    try:
        runtime.request_run()
        assert fixation_finished.wait(3), "Run fixation deadlocked after owner update"
        updater.join(2)
        assert not updater.is_alive()
        assert not update_errors
        if updated_cities:
            assert completion_finished.wait(2), "Fixed run did not complete"
            run_once.assert_awaited_once()
            searches = run_once.call_args.args[0]
            assert len(searches) == 1
            assert searches[0].search_id == "notebooks-astana"
            assert "/noutbuki/astana/?" in searches[0].url
            assert "filter_float_price%3Afrom%5D=70000" in searches[0].url
            assert "filter_float_price%3Ato%5D=250000" in searches[0].url
            coordinator.update_filters.assert_called_once_with(
                allowed_cities=updated_search.cities,
                minimum_price=updated_search.minimum_price,
                maximum_price=updated_search.maximum_price,
            )
            assert run_once.call_args.kwargs == {
                "run_timeout_seconds": settings.chrome_collector.run_timeout_seconds,
                "max_detail_pages": settings.chrome_collector.max_detail_pages,
                "navigation_timeout_ms": settings.chrome_collector.navigation_timeout_ms,
                "minimum_delay_ms": settings.chrome_collector.minimum_delay_ms,
        "backfill_start_page": 2,
            }
        else:
            snapshot = runtime.snapshot()
            assert snapshot.state == "failed"
            assert snapshot.error is not None
            assert "город" in snapshot.error.lower()
            assert runtime._active_run is None
            assert runtime._active_run_city is None
            run_once.assert_not_called()
            coordinator.update_filters.assert_not_called()
            assert runtime._last_successful_city == "pavlodar"
            assert (tmp_path / "collector" / "state.json").read_bytes() == previous_state
    finally:
        runtime.stop()
        updater.join(2)
    assert runtime._thread is None


def _unused_tcp_port() -> int:
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        return int(candidate.getsockname()[1])


@pytest.mark.parametrize(("owner_city", "key", "route"), [
    ("Экибастуз", "ekibastuz", "ekibastuz"),
    ("Pavlodar", "pavlodar", "pavlodar"),
    ("Аксу", "aksu", "aksu_5689"),
    ("Astana", "astana", "astana"),
    ("Алматы", "almaty", "alma-ata"),
])
def test_search_uses_explicit_verified_city_route_and_private_scope(
    tmp_path: Path, owner_city: str, key: str, route: str,
) -> None:
    from urllib.parse import parse_qs, urlsplit

    runtime = ChromeCollectorRuntime(_enabled_settings(tmp_path, (owner_city,)), tmp_path)
    search = runtime._searches()[0]
    assert search.search_id == f"notebooks-{key}"
    assert urlsplit(search.url).path.endswith(f"/noutbuki/{route}/")
    assert parse_qs(urlsplit(search.url).query)["search[private_business]"] == ["private"]


def test_discovery_overlap_is_durable_and_independent_per_city(tmp_path: Path) -> None:
    from ai_laptop_hunter.infrastructure.repositories.collector_discovery import (
        SQLiteCollectorDiscoveryRepository,
    )
    from ai_laptop_hunter.infrastructure.sqlite import initialize_database

    connection = initialize_database(tmp_path / "discovery.sqlite3")
    runtime = ChromeCollectorRuntime(
        _enabled_settings(tmp_path, ("Экибастуз", "Павлодар")), tmp_path
    )
    runtime._discovery = SQLiteCollectorDiscoveryRepository(connection)

    async def complete_run(next_page: int, expected_start: int, key: str) -> None:
        service = Mock(spec=ChromeCollectorRunService)
        service.run_once = AsyncMock(return_value=CollectorRunSnapshot(
            "discovery-run", "completed", "detail", 1, 10, "time_budget_reached", None, None,
            detail_count=1, detail_accepted_count=1, processed_count=1,
            next_backfill_page=next_page,
        ))
        runtime._start_run(service, Mock(spec=CollectorRunCoordinator))
        assert runtime._active_run is not None
        await runtime._active_run
        assert service.run_once.call_args.kwargs["backfill_start_page"] == expected_start
        assert service.run_once.call_args.args[0][0].search_id == f"notebooks-{key}"
        runtime._observe_active_run(cast(ChromeCollectorLoopbackServer, Mock(connected=True)))
        assert runtime.snapshot().state == "succeeded"

    try:
        asyncio.run(complete_run(7, 2, "ekibastuz"))
        asyncio.run(complete_run(4, 2, "pavlodar"))
        asyncio.run(complete_run(9, 6, "ekibastuz"))
        restored = ChromeCollectorRuntime(
            _enabled_settings(tmp_path, ("Экибастуз", "Павлодар")), tmp_path,
        )
        restored._discovery = SQLiteCollectorDiscoveryRepository(connection)
        assert restored._searches()[0].search_id == "notebooks-pavlodar"
        search = restored._searches()[0]
        assert restored._discovery.start_page("pavlodar", search.url) == 3
    finally:
        connection.close()


@pytest.mark.parametrize("state", ["failed", "cancelled"])
def test_automatic_cadence_starts_after_each_terminal_run(
    tmp_path: Path, state: RunState, monkeypatch: pytest.MonkeyPatch,
) -> None:
    initial_time = datetime(2026, 10, 3, tzinfo=UTC)
    from datetime import timedelta

    class Clock:
        current = initial_time

        @classmethod
        def now(cls, _tz: object = None) -> datetime:
            return cls.current

    monkeypatch.setattr("ai_laptop_hunter.application.collector_runtime.datetime", Clock)
    runtime = ChromeCollectorRuntime(_enabled_settings(tmp_path, ("Экибастуз",)), tmp_path)

    async def finish() -> None:
        task = asyncio.create_task(asyncio.sleep(0, result=CollectorRunSnapshot(
            "cadence", state, "detail", 0, 10, None, None, None,
        )))
        await task
        runtime._active_run = task
        runtime._active_run_city = "Экибастуз"
        runtime._observe_active_run(cast(ChromeCollectorLoopbackServer, Mock(connected=True)))

    asyncio.run(finish())
    assert runtime.snapshot().last_success_at is None
    runtime.request_automatic_run()
    assert not runtime._run_requested.is_set()
    Clock.current = initial_time + timedelta(
        minutes=runtime._current_settings().search.interval_minutes + 1
    )
    runtime.request_automatic_run()
    assert runtime._run_requested.is_set()


@pytest.mark.parametrize("legacy_city", ["ЭКИБАСТУЗ", "Ekibastuz", "ekibastuz"])
def test_legacy_city_alias_rotation_matches_current_canonical_settings(
    tmp_path: Path, legacy_city: str,
) -> None:
    state_path = tmp_path / "collector/state.json"
    state_path.parent.mkdir()
    state_path.write_text(json.dumps({
        "paused": False, "last_success_at": None, "last_successful_city": legacy_city,
    }), encoding="utf-8")
    runtime = ChromeCollectorRuntime(
        _enabled_settings(tmp_path, ("Ekibastuz", "Pavlodar")), tmp_path
    )
    assert runtime._searches()[0].search_id == "notebooks-pavlodar"
    assert _select_city(("Ekibastuz", "Павлодар", "ekibastuz"), legacy_city) == "Павлодар"


def test_fixed_run_excludes_another_enabled_city_from_the_detail_plan(tmp_path: Path) -> None:
    from datetime import timedelta

    from ai_laptop_hunter.application.ingestion import IngestOlxListing
    from ai_laptop_hunter.infrastructure.collector.protocol import (
        PROTOCOL_VERSION,
        DetailPlanMessage,
        ListingSummaryMessage,
        ListingSummaryPayload,
        RunStartedMessage,
        SearchPageCompleteMessage,
        SearchPageVerifiedMessage,
        SummaryPhaseCompleteMessage,
    )
    from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
    from ai_laptop_hunter.infrastructure.sqlite import initialize_database

    settings = _enabled_settings(tmp_path, ("Экибастуз", "Павлодар"))
    runtime = ChromeCollectorRuntime(settings, tmp_path)
    connection = initialize_database(tmp_path / "one-city.sqlite3")
    repository = SQLiteListingRepository(connection)
    coordinator = CollectorRunCoordinator(repository, IngestOlxListing(repository))

    async def collect(searches: tuple[SearchDefinition, ...], **_budgets: object) -> None:
        observed_at = datetime.now(UTC)
        search = searches[0]
        coordinator.create_run_request(
            searches, observed_at + timedelta(minutes=10), run_id="one-city",
            max_detail_pages=10, navigation_timeout_ms=30_000, minimum_delay_ms=3_000,
        )
        coordinator.handle(RunStartedMessage(
            type="run_started", protocol_version=PROTOCOL_VERSION,
            request_id="one-city-start", run_id="one-city",
        ))
        coordinator.handle(SearchPageVerifiedMessage(
            type="search_page_verified", protocol_version=PROTOCOL_VERSION,
            request_id="one-city-proof", run_id="one-city", search_id=search.search_id,
            page_number=1, page_url=search.url,
            private_active=True, business_active=False, all_active=False,
        ))
        for listing_id, city in (("selected", "Экибастуз"), ("otherenabled", "Павлодар")):
            coordinator.handle(ListingSummaryMessage(
                type="listing_summary", protocol_version=PROTOCOL_VERSION,
                request_id=f"one-city-{listing_id}", run_id="one-city",
                search_id=search.search_id, parser_contract_version="olx.kz-2026-10-03.1",
                observed_at=observed_at,
                listing=ListingSummaryPayload(
                    listing_id=listing_id,
                    listing_url=f"https://www.olx.kz/d/obyavlenie/example-ID{listing_id}.html",
                    title="Example notebook", price_text="100000 тг.",
                    location_date_text=f"{city} - today",
                ),
            ))
        coordinator.handle(SearchPageCompleteMessage(
            type="search_page_complete", protocol_version=PROTOCOL_VERSION,
            request_id="one-city-page", run_id="one-city", page_number=1,
            discovered_count=2, has_next_page=False,
        ))
        plan = coordinator.handle(SummaryPhaseCompleteMessage(
            type="summary_phase_complete", protocol_version=PROTOCOL_VERSION,
            request_id="one-city-phase", run_id="one-city", discovered_count=2,
        ))
        assert isinstance(plan, DetailPlanMessage)
        assert plan.listing_ids == ("selected",)
        assert coordinator.snapshot().candidate_count == 1
        assert coordinator.snapshot().summaries_discovered == 2

    async def exercise() -> None:
        service = Mock(spec=ChromeCollectorRunService)
        service.run_once = AsyncMock(side_effect=collect)
        runtime._start_run(service, coordinator)
        assert runtime._active_run_city == "Экибастуз"
        assert runtime._active_run is not None
        await runtime._active_run

    try:
        asyncio.run(exercise())
        assert runtime._current_settings().search.cities == settings.search.cities
        assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (0,)
    finally:
        connection.close()

import asyncio
import socket
import time
from dataclasses import replace
from pathlib import Path
from typing import cast
from unittest.mock import Mock

from ai_laptop_hunter.application.collector_run import CollectorRunSnapshot, RunState
from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.infrastructure.collector.loopback import ChromeCollectorLoopbackServer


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


def test_runtime_remains_inert_when_collection_gate_is_disabled(tmp_path: Path) -> None:
    settings = load_settings(Path("config/default.toml"), data_root=tmp_path)
    runtime = ChromeCollectorRuntime(settings, tmp_path)

    runtime.start()
    runtime.request_run()

    assert runtime.snapshot().enabled is False
    assert runtime.snapshot().state == "disabled"
    assert runtime.snapshot().phase is None
    assert runtime.snapshot().completed == 0
    assert runtime.snapshot().total == 0
    runtime.stop()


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


def test_request_during_active_run_coalesces_one_future_run(tmp_path: Path) -> None:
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

    assert runtime._run_requested.is_set()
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

    assert [search.search_id for search in searches] == [
        "notebooks-ekibastuz",
        "notebooks-astana",
    ]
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


def test_nationwide_search_supports_empty_and_one_sided_price_range(tmp_path: Path) -> None:
    base = load_settings(Path("config/default.toml"), data_root=tmp_path)
    minimum_only = replace(base, search=replace(base.search, cities=(), minimum_price=75_000))
    url = ChromeCollectorRuntime(minimum_only, tmp_path)._searches()[0].url
    assert "/noutbuki/?" in url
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
        runtime._observe_active_run(server)

    asyncio.run(observe("completed"))
    asyncio.run(observe("cancelled"))

    assert requested == ["refresh"]


def _unused_tcp_port() -> int:
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        return int(candidate.getsockname()[1])

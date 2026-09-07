import socket
import time
from dataclasses import replace
from pathlib import Path

from ai_laptop_hunter.application.collector_runtime import ChromeCollectorRuntime
from ai_laptop_hunter.config.loader import load_settings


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


def _unused_tcp_port() -> int:
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        return int(candidate.getsockname()[1])

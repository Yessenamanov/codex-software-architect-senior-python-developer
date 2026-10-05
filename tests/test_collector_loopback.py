import asyncio
import json
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from ai_laptop_hunter.config.models import ChromeCollectorSettings
from ai_laptop_hunter.infrastructure.collector.loopback import ChromeCollectorLoopbackServer
from ai_laptop_hunter.infrastructure.collector.pairing import PairingTokenStore
from ai_laptop_hunter.infrastructure.collector.protocol import (
    RunRequestedMessage,
    SearchDefinition,
)


def test_loopback_authenticates_and_rejects_replayed_request_ids(tmp_path: Path) -> None:
    asyncio.run(_exercise_server(tmp_path, _unused_tcp_port()))


def test_public_send_normalizes_stale_socket_failure(tmp_path: Path) -> None:
    asyncio.run(_exercise_stale_send(tmp_path))


def test_handler_failure_cancels_run_without_dropping_pairing(tmp_path: Path) -> None:
    asyncio.run(_exercise_handler_failure(tmp_path, _unused_tcp_port()))


def test_stale_handshakes_fail_before_connected_and_valid_build_reconnects(tmp_path: Path) -> None:
    asyncio.run(_exercise_contract_reconnect(tmp_path, _unused_tcp_port()))


def _unused_tcp_port() -> int:
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        return int(candidate.getsockname()[1])


def _settings(port: int) -> ChromeCollectorSettings:
    return ChromeCollectorSettings(
        enabled=True,
        host="127.0.0.1",
        port=port,
        allowed_extension_ids=("a" * 32,),
        max_message_bytes=262144,
        handshake_timeout_seconds=2,
    )


async def _authenticate(websocket: Any, extension_id: str, token: str) -> None:
    hello = {
        "type": "hello",
        "protocol_version": "2.1",
        "request_id": "one",
        "extension_id": extension_id,
        "client_version": "0.2.5",
        "collector_contract_version": "summary-detail-plan-v2",
        "client_build_id": "cookie-fresh-collector-0.2.5-plan-v2",
        "capabilities": ["summary_phase", "ordered_detail_plan", "multi_page_discovery",
                         "skippable_detail", "private_scope_verified", "separate_budgets"],
        "token": token,
    }
    await websocket.send(json.dumps(hello))
    assert json.loads(await websocket.recv())["type"] == "hello_ack"


async def _exercise_contract_reconnect(tmp_path: Path, port: int) -> None:
    from websockets.asyncio.client import connect
    from websockets.exceptions import ConnectionClosedError
    from websockets.typing import Origin

    extension_id = "a" * 32
    store = PairingTokenStore(tmp_path / "pairing.json")
    token = store.load_or_create().get_secret_value()
    url = f"ws://127.0.0.1:{port}"
    origin = Origin(f"chrome-extension://{extension_id}")
    server = ChromeCollectorLoopbackServer(_settings(port), store)
    await server.start()
    try:
        for override in (
            {"protocol_version": "1.0"},
            {"protocol_version": "2.0"},
            {"client_version": "0.2.3"},
            {"client_build_id": "cookie-fresh-collector-0.2.3-plan-v1"},
            {"collector_contract_version": "summary-detail-plan-v1"},
            {"client_version": "0.2.0", "client_build_id": "hunter-collector-0.2.0-plan-v1"},
            {"client_version": "0.2.0"},
            {"client_build_id": "hunter-collector-0.2.0-plan-v1"},
            {"client_version": "0.2.1", "client_build_id": "hunter-collector-0.2.1-plan-v1"},
            {"client_version": "0.2.1"},
            {"client_build_id": "hunter-collector-0.2.1-plan-v1"},
            {"client_version": "0.2.2", "client_build_id": "hunter-collector-0.2.2-plan-v1"},
            {"client_version": "0.2.2"},
            {"client_build_id": "hunter-collector-0.2.2-plan-v1"},
            {"collector_contract_version": "stale"},
            {"client_build_id": "stale"},
            {"capabilities": ["summary_phase"]},
        ):
            async with connect(url, origin=origin) as websocket:
                hello = {
                    "type": "hello", "protocol_version": "2.1", "request_id": "hello",
                    "extension_id": extension_id, "client_version": "0.2.5",
                    "collector_contract_version": "summary-detail-plan-v2",
                    "client_build_id": "cookie-fresh-collector-0.2.5-plan-v2",
                    "capabilities": ["summary_phase", "ordered_detail_plan", "multi_page_discovery",
                         "skippable_detail", "private_scope_verified", "separate_budgets"],
                    "token": token,
                }
                hello.update(override)
                await websocket.send(json.dumps(hello))
                with pytest.raises(ConnectionClosedError):
                    await websocket.recv()
                assert websocket.close_code == 1008
                assert server.connected is False
        async with connect(url, origin=origin) as websocket:
            await _authenticate(websocket, extension_id, token)
            assert server.connected is True
    finally:
        await server.stop()
    restarted = ChromeCollectorLoopbackServer(_settings(port), store)
    await restarted.start()
    try:
        async with connect(url, origin=origin) as websocket:
            await _authenticate(websocket, extension_id, token)
            assert restarted.connected is True
    finally:
        await restarted.stop()


async def _exercise_server(tmp_path: Path, port: int) -> None:
    from websockets.asyncio.client import connect
    from websockets.exceptions import ConnectionClosedError
    from websockets.typing import Origin

    extension_id = "a" * 32
    store = PairingTokenStore(tmp_path / "pairing.json")
    token = store.load_or_create().get_secret_value()
    server = ChromeCollectorLoopbackServer(_settings(port), store)
    await server.start()
    try:
        async with connect(
            f"ws://127.0.0.1:{port}", origin=Origin(f"chrome-extension://{extension_id}")
        ) as websocket:
            await _authenticate(websocket, extension_id, token)
            await websocket.send(
                json.dumps(
                    {
                        "type": "ping",
                        "protocol_version": "2.1",
                        "request_id": "ping-one",
                    }
                )
            )
            assert json.loads(await websocket.recv())["type"] == "pong"
            await websocket.send(
                json.dumps(
                    {
                        "type": "ping",
                        "protocol_version": "2.1",
                        "request_id": "ping-one",
                    }
                )
            )
            try:
                await websocket.recv()
            except ConnectionClosedError:
                assert websocket.close_code == 1008
            else:
                raise AssertionError("A replayed request ID must close the connection")
    finally:
        await server.stop()


async def _exercise_handler_failure(tmp_path: Path, port: int) -> None:
    from websockets.asyncio.client import connect
    from websockets.typing import Origin

    async def failing_handler(_message: object) -> None:
        raise RuntimeError("simulated ingestion failure")

    extension_id = "a" * 32
    store = PairingTokenStore(tmp_path / "pairing.json")
    token = store.load_or_create().get_secret_value()
    server = ChromeCollectorLoopbackServer(_settings(port), store, failing_handler)
    await server.start()
    try:
        async with connect(
            f"ws://127.0.0.1:{port}", origin=Origin(f"chrome-extension://{extension_id}")
        ) as websocket:
            await _authenticate(websocket, extension_id, token)
            await websocket.send(
                json.dumps(
                    {
                        "type": "run_started",
                        "protocol_version": "2.1",
                        "request_id": "run-started-one",
                        "run_id": "run-one",
                    }
                )
            )
            cancellation = json.loads(await websocket.recv())
            assert cancellation["type"] == "cancel_run"
            assert cancellation["run_id"] == "run-one"

            await websocket.send(
                json.dumps(
                    {
                        "type": "ping",
                        "protocol_version": "2.1",
                        "request_id": "ping-after-handler-error",
                    }
                )
            )
            assert json.loads(await websocket.recv())["type"] == "pong"
            assert server.connected is True
    finally:
        await server.stop()


async def _exercise_stale_send(tmp_path: Path) -> None:
    class _BrokenConnection:
        async def send(self, _payload: str) -> None:
            raise RuntimeError("stale socket")

    store = PairingTokenStore(tmp_path / "pairing.json")
    server = ChromeCollectorLoopbackServer(_settings(1), store)
    server._connection = _BrokenConnection()
    request = SearchDefinition(search_id="notebooks", url="https://www.olx.kz/list/?search%5Bprivate_business%5D=private")
    message = RunRequestedMessage(
        protocol_version="2.1",
        request_id="request-one",
        run_id="run-one",
        searches=(request,),
        deadline=datetime(2026, 9, 15, tzinfo=UTC),
        target_processed_count=1, max_detail_attempts=4,
        max_search_pages=3, backfill_start_page=2,
        navigation_timeout_ms=5_000,
        inter_detail_delay_ms=3_000,
    )
    with pytest.raises(ConnectionError, match="lost while sending"):
        await server.send(message)
    assert server.connected is False

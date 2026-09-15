import asyncio
import json
import socket
from datetime import UTC, datetime
from pathlib import Path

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
        max_message_bytes=65536,
        handshake_timeout_seconds=2,
    )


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
            hello = {
                "type": "hello",
                "protocol_version": "1.0",
                "request_id": "one",
                "extension_id": extension_id,
                "client_version": "0.1.0",
                "token": token,
            }
            await websocket.send(json.dumps(hello))
            assert json.loads(await websocket.recv())["type"] == "hello_ack"
            await websocket.send(
                json.dumps(
                    {
                        "type": "ping",
                        "protocol_version": "1.0",
                        "request_id": "ping-one",
                    }
                )
            )
            assert json.loads(await websocket.recv())["type"] == "pong"
            await websocket.send(
                json.dumps(
                    {
                        "type": "ping",
                        "protocol_version": "1.0",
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


async def _exercise_stale_send(tmp_path: Path) -> None:
    class _BrokenConnection:
        async def send(self, _payload: str) -> None:
            raise RuntimeError("stale socket")

    store = PairingTokenStore(tmp_path / "pairing.json")
    server = ChromeCollectorLoopbackServer(_settings(1), store)
    server._connection = _BrokenConnection()
    request = SearchDefinition(search_id="notebooks", url="https://www.olx.kz/list/")
    message = RunRequestedMessage(
        protocol_version="1.0",
        request_id="request-one",
        run_id="run-one",
        searches=(request,),
        deadline=datetime(2026, 9, 15, tzinfo=UTC),
        max_detail_pages=1,
        navigation_timeout_ms=5_000,
        minimum_delay_ms=1_000,
    )
    with pytest.raises(ConnectionError, match="lost while sending"):
        await server.send(message)
    assert server.connected is False

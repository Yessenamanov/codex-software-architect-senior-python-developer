import asyncio
import json
import socket
from pathlib import Path

from ai_laptop_hunter.config.models import ChromeCollectorSettings
from ai_laptop_hunter.infrastructure.collector.loopback import ChromeCollectorLoopbackServer
from ai_laptop_hunter.infrastructure.collector.pairing import PairingTokenStore


def test_loopback_authenticates_and_rejects_replayed_request_ids(tmp_path: Path) -> None:
    asyncio.run(_exercise_server(tmp_path, _unused_tcp_port()))


def _unused_tcp_port() -> int:
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        return int(candidate.getsockname()[1])


async def _exercise_server(tmp_path: Path, port: int) -> None:
    from websockets.asyncio.client import connect
    from websockets.exceptions import ConnectionClosedError
    from websockets.typing import Origin

    extension_id = "a" * 32
    store = PairingTokenStore(tmp_path / "pairing.json")
    token = store.load_or_create().get_secret_value()
    settings = ChromeCollectorSettings(
        enabled=True,
        host="127.0.0.1",
        port=port,
        allowed_extension_ids=(extension_id,),
        max_message_bytes=65536,
        handshake_timeout_seconds=2,
    )
    server = ChromeCollectorLoopbackServer(settings, store)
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
                    {"type": "ping", "protocol_version": "1.0", "request_id": "ping-one"}
                )
            )
            assert json.loads(await websocket.recv())["type"] == "pong"
            await websocket.send(
                json.dumps(
                    {"type": "ping", "protocol_version": "1.0", "request_id": "ping-one"}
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

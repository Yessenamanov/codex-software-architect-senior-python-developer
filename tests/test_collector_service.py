import asyncio
import json
import socket
from pathlib import Path
from typing import Any

import pytest

from ai_laptop_hunter.application.collector_run import CollectorRunCoordinator
from ai_laptop_hunter.application.collector_service import ChromeCollectorRunService
from ai_laptop_hunter.application.ingestion import IngestOlxListing
from ai_laptop_hunter.config.models import ChromeCollectorSettings
from ai_laptop_hunter.infrastructure.collector.loopback import ChromeCollectorLoopbackServer
from ai_laptop_hunter.infrastructure.collector.pairing import PairingTokenStore
from ai_laptop_hunter.infrastructure.collector.protocol import (
    PROTOCOL_VERSION,
    ClientMessage,
    RunCompletedMessage,
    RunStartedMessage,
    SearchDefinition,
    ServerMessage,
    SummaryPhaseCompleteMessage,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_manual_service_deduplicates_repeat_and_records_one_price_change(tmp_path: Path) -> None:
    asyncio.run(_exercise_three_runs(tmp_path, _unused_tcp_port()))


def test_transport_disconnect_terminalizes_run_and_allows_reconnect(tmp_path: Path) -> None:
    asyncio.run(_exercise_disconnect_recovery(tmp_path))


def _unused_tcp_port() -> int:
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        return int(candidate.getsockname()[1])


async def _exercise_three_runs(tmp_path: Path, port: int) -> None:
    from websockets.asyncio.client import connect
    from websockets.typing import Origin

    extension_id = "a" * 32
    store = PairingTokenStore(tmp_path / "pairing.json")
    connection = initialize_database(tmp_path / "application.sqlite3")
    repository = SQLiteListingRepository(connection)
    coordinator = CollectorRunCoordinator(repository, IngestOlxListing(repository))

    async def handle(message: ClientMessage) -> ServerMessage | None:
        return coordinator.handle(message)

    server = ChromeCollectorLoopbackServer(
        ChromeCollectorSettings(
            enabled=True,
            host="127.0.0.1",
            port=port,
            allowed_extension_ids=(extension_id,),
            max_message_bytes=65536,
            handshake_timeout_seconds=2,
        ),
        store,
        handle,
    )
    service = ChromeCollectorRunService(server, coordinator)
    await service.start()
    try:
        async with connect(
            f"ws://127.0.0.1:{port}", origin=Origin(f"chrome-extension://{extension_id}")
        ) as websocket:
            await websocket.send(
                json.dumps(
                    {
                        "type": "hello",
                        "protocol_version": "2.0",
                        "request_id": "hello-one",
                        "extension_id": extension_id,
                        "client_version": "0.2.3",
                        "collector_contract_version": "summary-detail-plan-v1",
                        "client_build_id": "cookie-fresh-collector-0.2.3-plan-v1",
                        "capabilities": [
                            "summary_phase", "ordered_detail_plan", "strict_detail_plan"
                        ],
                        "token": store.load_or_create().get_secret_value(),
                    }
                )
            )
            assert json.loads(await websocket.recv())["type"] == "hello_ack"
            await service.wait_for_extension(1)

            detail_counts = []
            for index, price in enumerate(("175 000 тг.", "175 000 тг.", "160 000 тг."), 1):
                extension = asyncio.create_task(_simulate_extension_run(websocket, index, price))
                snapshot = await service.run_once(
                    (
                        SearchDefinition(
                            search_id="notebooks",
                            url="https://www.olx.kz/list/q-notebook/",
                        ),
                    ),
                    run_timeout_seconds=5,
                    minimum_delay_ms=0,
                )
                detail_counts.append(await extension)
                assert snapshot.state == "completed"

            assert detail_counts == [1, 0, 1]
            assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone()[0] == 1
            assert connection.execute("SELECT COUNT(*) FROM listing_snapshots").fetchone()[0] == 2
            assert connection.execute("SELECT COUNT(*) FROM price_history").fetchone()[0] == 1
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        await service.stop()
        connection.close()


async def _exercise_disconnect_recovery(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "disconnect.sqlite3")
    repository = SQLiteListingRepository(connection)
    coordinator = CollectorRunCoordinator(repository, IngestOlxListing(repository))
    server = _FakeServer()
    service = ChromeCollectorRunService(server, coordinator)  # type: ignore[arg-type]
    searches = (SearchDefinition(search_id="notebooks", url="https://www.olx.kz/list/"),)

    first = asyncio.create_task(
        service.run_once(searches, run_timeout_seconds=5, max_detail_pages=1)
    )
    await _wait_until(lambda: len(server.sent) == 1)
    first_request = server.sent[-1]
    coordinator.handle(
        RunStartedMessage(
            type="run_started",
            protocol_version=PROTOCOL_VERSION,
            request_id="first-started",
            run_id=first_request.run_id,
        )
    )
    server.connected = False
    with pytest.raises(ConnectionError, match="disconnected"):
        await first
    assert coordinator.snapshot().state == "failed"

    server.connected = True
    second = asyncio.create_task(
        service.run_once(searches, run_timeout_seconds=5, max_detail_pages=1)
    )
    await _wait_until(lambda: len(server.sent) == 2)
    second_request = server.sent[-1]
    assert second_request.run_id != first_request.run_id
    coordinator.handle(
        RunStartedMessage(
            type="run_started",
            protocol_version=PROTOCOL_VERSION,
            request_id="second-started",
            run_id=second_request.run_id,
        )
    )
    coordinator.handle(
        SummaryPhaseCompleteMessage(
            type="summary_phase_complete", protocol_version=PROTOCOL_VERSION,
            request_id="second-phase", run_id=second_request.run_id, discovered_count=0,
        )
    )
    coordinator.handle(
        RunCompletedMessage(
            type="run_completed",
            protocol_version=PROTOCOL_VERSION,
            request_id="second-completed",
            run_id=second_request.run_id,
            discovered_count=0,
            planned_count=0,
            detail_count=0,
            processed_count=0,
            detail_budget=1,
            exhaustion_reason="results_exhausted",
        )
    )
    assert (await second).state == "completed"
    connection.close()


async def _simulate_extension_run(websocket: Any, index: int, price: str) -> int:
    request = json.loads(await websocket.recv())
    assert request["type"] == "run_requested"
    run_id = request["run_id"]
    target = int(request["max_detail_pages"])
    await _send(websocket, "run_started", f"started-{index}", run_id)
    listing = {
        "listing_id": "fixture1",
        "listing_url": "https://www.olx.kz/d/obyavlenie/example-IDfixture1.html",
        "title": "Example notebook",
        "price_text": price,
        "location_date_text": "Example city - today",
        "preview_image_url": None,
    }
    await _send(
        websocket,
        "listing_summary",
        f"summary-{index}",
        run_id,
        search_id="notebooks",
        parser_contract_version="olx.kz-2026-09-08.1",
        observed_at="2026-09-07T09:30:00Z",
        listing=listing,
    )
    acknowledgement = json.loads(await websocket.recv())
    assert acknowledgement["type"] == "summary_ack"
    await _send(websocket, "summary_phase_complete", f"phase-{index}", run_id, discovered_count=1)
    plan = json.loads(await websocket.recv())
    assert plan["type"] == "detail_plan"
    detail_count = len(plan["listing_ids"])
    if detail_count:
        await _send(
            websocket,
            "listing_detail",
            f"detail-{index}",
            run_id,
            parser_contract_version="olx.kz-2026-09-08.1",
            observed_at="2026-09-07T09:30:00Z",
            listing={
                "listing_id": listing["listing_id"],
                "listing_url": listing["listing_url"],
                "title": listing["title"],
                "price_text": price,
                "description": "Intel Core i5, 16 GB RAM, 512 GB SSD",
                "published_at_text": "Published today",
                "photo_urls": [],
            },
        )
        accepted = json.loads(await websocket.recv())
        assert accepted["type"] == "listing_accepted"
        processed_count = int(accepted["counts_toward_limit"])
    else:
        processed_count = 0
    await _send(
        websocket,
        "run_completed",
        f"completed-{index}",
        run_id,
        discovered_count=1,
        planned_count=detail_count,
        detail_count=detail_count,
        processed_count=processed_count,
        detail_budget=target,
        exhaustion_reason=("target_reached" if detail_count == target else "results_exhausted"),
    )
    return detail_count


async def _send(
    websocket: Any,
    message_type: str,
    request_id: str,
    run_id: str,
    **fields: object,
) -> None:
    await websocket.send(
        json.dumps(
            {
                "type": message_type,
                "protocol_version": "2.0",
                "request_id": request_id,
                "run_id": run_id,
                **fields,
            }
        )
    )


async def _wait_until(predicate: Any) -> None:
    deadline = asyncio.get_running_loop().time() + 1
    while not predicate():
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError("Timed out waiting for async test state")
        await asyncio.sleep(0.01)


class _FakeServer:
    def __init__(self) -> None:
        self.connected = True
        self.sent: list[Any] = []

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        self.connected = False

    async def send(self, message: Any) -> None:
        if not self.connected:
            raise ConnectionError("not connected")
        self.sent.append(message)

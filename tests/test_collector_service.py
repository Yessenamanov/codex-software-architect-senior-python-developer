import asyncio
import json
import socket
from datetime import UTC, datetime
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
    SearchPageCompleteMessage,
    SearchPageVerifiedMessage,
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
    coordinator = CollectorRunCoordinator(
        repository, IngestOlxListing(repository),
        clock=lambda: datetime(2026, 9, 7, 9, 30, tzinfo=UTC),
    )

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
                        "protocol_version": "2.1",
                        "request_id": "hello-one",
                        "extension_id": extension_id,
                        "client_version": "0.2.4",
                        "collector_contract_version": "summary-detail-plan-v2",
                        "client_build_id": "cookie-fresh-collector-0.2.4-plan-v2",
                        "capabilities": [
                            "summary_phase", "ordered_detail_plan", "multi_page_discovery",
                         "skippable_detail", "private_scope_verified", "separate_budgets"],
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
                            url="https://www.olx.kz/list/q-notebook/?search%5Bprivate_business%5D=private",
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
    coordinator = CollectorRunCoordinator(
        repository, IngestOlxListing(repository),
        clock=lambda: datetime(2026, 9, 7, 9, 30, tzinfo=UTC),
    )
    server = _FakeServer()
    service = ChromeCollectorRunService(server, coordinator)  # type: ignore[arg-type]
    searches = (SearchDefinition(search_id="notebooks", url="https://www.olx.kz/list/?search%5Bprivate_business%5D=private"),)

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
    coordinator.handle(SearchPageVerifiedMessage(
        type="search_page_verified", protocol_version=PROTOCOL_VERSION,
        request_id="second-page", run_id=second_request.run_id,
        search_id="notebooks", page_number=1,
        page_url="https://www.olx.kz/list/?search%5Bprivate_business%5D=private",
        private_active=True, business_active=False, all_active=False,
    ))
    coordinator.handle(SearchPageCompleteMessage(
        type="search_page_complete", protocol_version=PROTOCOL_VERSION,
        request_id="second-page-complete", run_id=second_request.run_id,
        page_number=1, discovered_count=0, has_next_page=False,
    ))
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
            summaries_discovered=0,
            planned_count=0,
            detail_accepted_count=0,
            processed_count=0,
            target_processed_count=1,
            exhaustion_reason="results_exhausted",
            search_pages_scanned=1, candidate_count=0,
        detail_attempt_count=0, detail_skipped_count=0,
    )
    )
    assert (await second).state == "completed"
    connection.close()


async def _simulate_extension_run(websocket: Any, index: int, price: str) -> int:
    request = json.loads(await websocket.recv())
    assert request["type"] == "run_requested"
    run_id = request["run_id"]
    target = int(request["target_processed_count"])
    await _send(websocket, "run_started", f"started-{index}", run_id)
    await _send(
        websocket, "search_page_verified", f"verified-{index}", run_id,
        search_id="notebooks", page_number=1, page_url=request["searches"][0]["url"],
        private_active=True, business_active=False, all_active=False,
    )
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
        parser_contract_version="olx.kz-2026-10-03.1",
        observed_at="2026-09-07T09:30:00Z",
        listing=listing,
    )
    acknowledgement = json.loads(await websocket.recv())
    assert acknowledgement["type"] == "summary_ack"
    await _send(
        websocket, "search_page_complete", f"page-complete-{index}", run_id,
        page_number=1, discovered_count=1, has_next_page=False,
    )
    await _send(websocket, "summary_phase_complete", f"phase-{index}", run_id, discovered_count=1)
    plan = json.loads(await websocket.recv())
    assert plan["type"] == "detail_plan"
    detail_count = len(plan["listing_ids"])
    if detail_count:
        await _send(
            websocket, "detail_attempt_started", f"attempt-{index}", run_id,
            listing_id=listing["listing_id"], attempt_number=1,
        )
        await _send(
            websocket,
            "listing_detail",
            f"detail-{index}",
            run_id,
            parser_contract_version="olx.kz-2026-10-03.1",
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
        search_pages_scanned=1, summaries_discovered=1,
        candidate_count=detail_count, planned_count=detail_count,
        detail_attempt_count=detail_count, detail_accepted_count=detail_count,
        detail_skipped_count=0, processed_count=processed_count,
        target_processed_count=target,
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
                "protocol_version": "2.1",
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


def test_overall_time_budget_preserves_successful_prefix_as_partial_completion(
    tmp_path: Path,
) -> None:
    asyncio.run(_exercise_partial_completion(tmp_path))


async def _exercise_partial_completion(tmp_path: Path) -> None:
    from test_collector_run import _attempt, _deliver_detail, _detail, _page, _plan, _summary

    connection = initialize_database(tmp_path / "service-partial.sqlite3")
    repository = SQLiteListingRepository(connection)
    coordinator = CollectorRunCoordinator(
        repository, IngestOlxListing(repository),
        clock=lambda: datetime(2026, 9, 7, 9, 30, tzinfo=UTC),
    )
    server = _FakeServer()
    service = ChromeCollectorRunService(server, coordinator)  # type: ignore[arg-type]
    searches = (SearchDefinition(
        search_id="notebooks", url="https://www.olx.kz/list/q-notebook/?search[private_business]=private",
    ),)
    try:
        task = asyncio.create_task(service.run_once(
            searches, run_timeout_seconds=1, max_detail_pages=2,
        ))
        await _wait_until(lambda: len(server.sent) == 1)
        run_id = server.sent[0].run_id
        coordinator.handle(RunStartedMessage(
            type="run_started", protocol_version=PROTOCOL_VERSION,
            request_id="partial-started", run_id=run_id,
        ))
        coordinator.handle(_page(run_id, 1))
        for listing_id in ("fixture1", "fixture2"):
            coordinator.handle(_summary(run_id, "100000 тг.", listing_id))
        _plan(coordinator, run_id, 2)
        _deliver_detail(coordinator, _detail(run_id, "100000 тг."))
        _attempt(coordinator, run_id, "fixture2")
        result = await task
        assert result.state == "completed" and result.exhaustion_reason == "time_budget_reached"
        assert result.processed_count == result.detail_accepted_count == 1
        assert result.detail_attempt_count == 2 and result.detail_skipped_count == 0
        assert server.sent[-1].type == "cancel_run"
        assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (1,)
    finally:
        connection.close()

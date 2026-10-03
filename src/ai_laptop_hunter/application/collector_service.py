"""Async service that owns bounded manual Chrome collection runs."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import UTC, datetime, timedelta

from ai_laptop_hunter.application.collector_run import (
    CollectorRunCoordinator,
    CollectorRunSnapshot,
)
from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.infrastructure.collector.loopback import ChromeCollectorLoopbackServer
from ai_laptop_hunter.infrastructure.collector.protocol import SearchDefinition


class ChromeCollectorRunService:
    """Serialize run requests over one authenticated extension connection."""

    def __init__(
        self,
        server: ChromeCollectorLoopbackServer,
        coordinator: CollectorRunCoordinator,
    ) -> None:
        self._server = server
        self._coordinator = coordinator
        self._run_lock = asyncio.Lock()

    async def start(self) -> None:
        await self._server.start()

    async def stop(self) -> None:
        self._coordinator.cancel_active()
        await self._server.stop()

    async def wait_for_extension(self, timeout_seconds: float) -> None:
        if timeout_seconds <= 0:
            raise ValueError("Extension connection timeout must be positive")
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while not self._server.connected:
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError("Chrome extension did not connect before the timeout")
            await asyncio.sleep(0.05)

    async def run_once(
        self,
        searches: tuple[SearchDefinition, ...],
        *,
        run_timeout_seconds: int = 1800,
        max_detail_pages: int = 10,
        navigation_timeout_ms: int = 30_000,
        minimum_delay_ms: int = 3_000,
        backfill_start_page: int = 2,
    ) -> CollectorRunSnapshot:
        if run_timeout_seconds <= 0:
            raise ValueError("Collection run timeout must be positive")
        async with self._run_lock:
            connected_at_start = self._server.connected
            if not connected_at_start:
                raise ConnectionError("Chrome collector is not connected")
            request = self._coordinator.create_run_request(
                searches,
                datetime.now(UTC) + timedelta(seconds=run_timeout_seconds),
                max_detail_pages=max_detail_pages,
                navigation_timeout_ms=navigation_timeout_ms,
                minimum_delay_ms=minimum_delay_ms,
                backfill_start_page=backfill_start_page,
            )
            try:
                await self._server.send(request)
                loop = asyncio.get_running_loop()
                deadline = loop.time() + run_timeout_seconds
                while True:
                    snapshot = self._coordinator.snapshot()
                    if snapshot.state in {"completed", "failed", "cancelled"}:
                        return snapshot
                    if not self._server.connected:
                        detail = "Chrome collector disconnected during the run"
                        self._coordinator.abort_active("desktop_unavailable", detail)
                        raise ConnectionError(detail)
                    if loop.time() >= deadline:
                        cancel_request = self._coordinator.create_cancel_request()
                        completed = self._coordinator.complete_time_budget()
                        # Completed work survives best-effort timeout cancellation.
                        with suppress(ConnectionError):
                            await self._server.send(cancel_request)
                        return completed
                    await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                self._coordinator.cancel_active()
                raise
            except ConnectionError:
                self._coordinator.abort_active(
                    "desktop_unavailable",
                    "Chrome collector transport became unavailable",
                )
                raise

    async def cancel(self) -> None:
        try:
            request = self._coordinator.create_cancel_request()
        except SourceContractError:
            return
        try:
            await self._server.send(request)
        except ConnectionError:
            self._coordinator.cancel_active()
            raise

    async def _cancel_after_timeout(self) -> None:
        try:
            await self.cancel()
        except ConnectionError:
            return

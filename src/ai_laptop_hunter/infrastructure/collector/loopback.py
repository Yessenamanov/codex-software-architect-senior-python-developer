"""Authenticated loopback WebSocket server for the Chrome extension."""

from __future__ import annotations

import asyncio
import hmac
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any, cast
from uuid import uuid4

from ai_laptop_hunter.__about__ import __version__
from ai_laptop_hunter.config.models import ChromeCollectorSettings
from ai_laptop_hunter.domain.errors import ConfigurationError, SourceContractError
from ai_laptop_hunter.infrastructure.collector.pairing import PairingTokenStore
from ai_laptop_hunter.infrastructure.collector.protocol import (
    PROTOCOL_VERSION,
    CancelRunMessage,
    ClientMessage,
    HelloMessage,
    PingMessage,
    ServerMessage,
    hello_ack,
    parse_client_message,
    pong,
    serialize_server_message,
)

LOGGER = logging.getLogger(__name__)
MessageHandler = Callable[[ClientMessage], Awaitable[ServerMessage | None]]
_MAX_TRACKED_REQUEST_IDS = 4_096


class ChromeCollectorLoopbackServer:
    def __init__(
        self,
        settings: ChromeCollectorSettings,
        pairing_store: PairingTokenStore,
        message_handler: MessageHandler | None = None,
    ) -> None:
        self._settings = settings
        self._pairing_store = pairing_store
        self._message_handler = message_handler
        self._server: Any | None = None
        self._connection: Any | None = None
        self._send_lock = asyncio.Lock()

    async def start(self) -> None:
        if not self._settings.enabled:
            raise ConfigurationError("Chrome collector is disabled")
        if not self._settings.allowed_extension_ids:
            raise ConfigurationError("Chrome collector has no allowed extension ID")
        try:
            from websockets.asyncio.server import serve
        except ImportError as error:
            raise ConfigurationError("Chrome collector dependency is not installed") from error

        origins = cast(
            Any,
            [
                f"chrome-extension://{extension_id}"
                for extension_id in self._settings.allowed_extension_ids
            ],
        )
        self._server = await serve(
            self._handle_connection,
            self._settings.host,
            self._settings.port,
            origins=origins,
            compression=None,
            open_timeout=self._settings.handshake_timeout_seconds,
            ping_interval=20,
            ping_timeout=20,
            close_timeout=5,
            max_size=self._settings.max_message_bytes,
            max_queue=8,
            server_header=None,
        )

    async def stop(self) -> None:
        if self._server is None:
            return
        self._server.close()
        await self._server.wait_closed()
        self._server = None

    @property
    def connected(self) -> bool:
        return self._connection is not None

    async def send(self, message: ServerMessage) -> None:
        """Send one validated message and normalize a stale socket to ConnectionError."""
        connection = self._connection
        if connection is None:
            raise ConnectionError("Chrome collector is not connected")
        try:
            await self._send_to(connection, serialize_server_message(message))
        except Exception as error:  # WebSocket implementations use provider-specific errors.
            if self._connection is connection:
                self._connection = None
            raise ConnectionError("Chrome collector connection was lost while sending") from error

    async def _handle_connection(self, connection: Any) -> None:
        try:
            raw = await asyncio.wait_for(
                connection.recv(), timeout=self._settings.handshake_timeout_seconds
            )
            if not isinstance(raw, str):
                await connection.close(code=1003, reason="text messages required")
                return
            try:
                hello = parse_client_message(raw)
            except SourceContractError:
                await connection.close(code=1008, reason="incompatible collector extension")
                return
            if not isinstance(hello, HelloMessage) or not self._authenticate(hello):
                await connection.close(code=1008, reason="authentication failed")
                return
            if self._connection is not None:
                await connection.close(code=1013, reason="collector already connected")
                return
            self._connection = connection
            await self._send_to(connection, hello_ack(hello.request_id, __version__))
            request_order = deque([hello.request_id])
            seen_request_ids = {hello.request_id}
            async for frame in connection:
                if not isinstance(frame, str):
                    await connection.close(code=1003, reason="text messages required")
                    return
                message = parse_client_message(frame)
                if message.request_id in seen_request_ids:
                    await connection.close(code=1008, reason="replayed request ID")
                    return
                seen_request_ids.add(message.request_id)
                request_order.append(message.request_id)
                if len(request_order) > _MAX_TRACKED_REQUEST_IDS:
                    seen_request_ids.discard(request_order.popleft())
                if isinstance(message, PingMessage):
                    await self._send_to(connection, pong(message.request_id))
                elif self._message_handler is not None:
                    try:
                        response = await self._message_handler(message)
                    except Exception:
                        cancellation = _cancel_after_handler_failure(message)
                        if cancellation is None:
                            raise
                        LOGGER.exception(
                            "Collector run message failed; cancelling the run "
                            "without dropping pairing"
                        )
                        await self._send_to(
                            connection, serialize_server_message(cancellation)
                        )
                        continue
                    if response is not None:
                        await self._send_to(connection, serialize_server_message(response))
        except (TimeoutError, SourceContractError):
            await connection.close(code=1008, reason="invalid collector message")
        finally:
            if self._connection is connection:
                self._connection = None

    def _authenticate(self, hello: HelloMessage) -> bool:
        if hello.extension_id not in self._settings.allowed_extension_ids:
            return False
        expected = self._pairing_store.load_or_create().get_secret_value()
        return hmac.compare_digest(hello.token.get_secret_value(), expected)

    async def _send_to(self, connection: Any, payload: str) -> None:
        async with self._send_lock:
            await connection.send(payload)


def _cancel_after_handler_failure(message: ClientMessage) -> CancelRunMessage | None:
    """Cancel only the affected run while keeping the authenticated socket reusable."""
    run_id = getattr(message, "run_id", None)
    if not isinstance(run_id, str) or not run_id:
        return None
    return CancelRunMessage(
        protocol_version=PROTOCOL_VERSION,
        request_id=uuid4().hex,
        run_id=run_id,
    )

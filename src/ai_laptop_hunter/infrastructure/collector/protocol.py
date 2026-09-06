"""Strict first-stage messages for the Chrome collector protocol."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter, ValidationError

from ai_laptop_hunter.domain.errors import SourceContractError

PROTOCOL_VERSION = "1.0"
MAX_REQUEST_ID_LENGTH = 128


class _Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    protocol_version: Literal["1.0"]
    request_id: str = Field(min_length=1, max_length=MAX_REQUEST_ID_LENGTH)


class HelloMessage(_Message):
    type: Literal["hello"]
    extension_id: str = Field(pattern=r"^[a-p]{32}$")
    client_version: str = Field(min_length=1, max_length=32)
    token: SecretStr = Field(min_length=32, max_length=256)


class PingMessage(_Message):
    type: Literal["ping"]


ClientMessage = Annotated[HelloMessage | PingMessage, Field(discriminator="type")]
_CLIENT_MESSAGE_ADAPTER: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)


def parse_client_message(raw: str) -> ClientMessage:
    """Parse one untrusted client frame with strict type and field validation."""
    try:
        payload = json.loads(raw)
        return _CLIENT_MESSAGE_ADAPTER.validate_python(payload)
    except (json.JSONDecodeError, ValidationError) as error:
        raise SourceContractError("Chrome collector sent an invalid protocol message") from error


def hello_ack(request_id: str, server_version: str) -> str:
    return json.dumps(
        {
            "type": "hello_ack",
            "protocol_version": PROTOCOL_VERSION,
            "request_id": request_id,
            "server_version": server_version,
        },
        separators=(",", ":"),
    )


def pong(request_id: str) -> str:
    return json.dumps(
        {"type": "pong", "protocol_version": PROTOCOL_VERSION, "request_id": request_id},
        separators=(",", ":"),
    )

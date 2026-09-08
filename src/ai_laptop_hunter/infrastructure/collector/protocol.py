"""Strict, versioned messages for the Chrome collector protocol."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    TypeAdapter,
    ValidationError,
    field_validator,
)

from ai_laptop_hunter.domain.errors import SourceContractError

PROTOCOL_VERSION: Literal["1.0"] = "1.0"
OLX_PARSER_CONTRACT_VERSION: Literal["olx.kz-2026-09-08.1"] = "olx.kz-2026-09-08.1"
MAX_REQUEST_ID_LENGTH = 128
_OLX_IMAGE_HOST = "apollo.olxcdn.com"

CollectorErrorCode = Literal[
    "desktop_unavailable",
    "authentication_failed",
    "protocol_incompatible",
    "navigation_timeout",
    "access_denied",
    "captcha_required",
    "login_required",
    "selector_contract_changed",
    "listing_identity_mismatch",
    "payload_rejected",
    "run_cancelled",
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Message(_StrictModel):
    protocol_version: Literal["1.0"]
    request_id: str = Field(min_length=1, max_length=MAX_REQUEST_ID_LENGTH)


class _RunMessage(_Message):
    run_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")


class HelloMessage(_Message):
    type: Literal["hello"]
    extension_id: str = Field(pattern=r"^[a-p]{32}$")
    client_version: str = Field(min_length=1, max_length=32)
    token: SecretStr = Field(min_length=32, max_length=256)


class PingMessage(_Message):
    type: Literal["ping"]


class RunStartedMessage(_RunMessage):
    type: Literal["run_started"]


class ListingSummaryPayload(_StrictModel):
    listing_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9]+$")
    listing_url: str = Field(min_length=1, max_length=2048)
    title: str = Field(min_length=1, max_length=512)
    price_text: str | None = Field(default=None, max_length=128)
    location_date_text: str | None = Field(default=None, max_length=512)
    preview_image_url: str | None = Field(default=None, max_length=2048)

    @field_validator("listing_url")
    @classmethod
    def validate_listing_url(cls, value: str) -> str:
        return _validated_olx_listing_url(value)

    @field_validator("preview_image_url")
    @classmethod
    def validate_preview_image_url(cls, value: str | None) -> str | None:
        return None if value is None else _validated_olx_photo_url(value)


class ListingDetailPayload(_StrictModel):
    listing_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9]+$")
    listing_url: str = Field(min_length=1, max_length=2048)
    title: str = Field(min_length=1, max_length=512)
    price_text: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=20_000)
    published_at_text: str | None = Field(default=None, max_length=512)
    photo_urls: tuple[str, ...] = Field(max_length=50)

    @field_validator("listing_url")
    @classmethod
    def validate_listing_url(cls, value: str) -> str:
        return _validated_olx_listing_url(value)

    @field_validator("photo_urls")
    @classmethod
    def validate_photo_urls(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(_validated_olx_photo_url(value) for value in values)


class ListingSummaryMessage(_RunMessage):
    type: Literal["listing_summary"]
    search_id: str = Field(min_length=1, max_length=64)
    parser_contract_version: Literal["olx.kz-2026-09-08.1"]
    observed_at: datetime
    listing: ListingSummaryPayload

    @field_validator("observed_at")
    @classmethod
    def validate_observed_at(cls, value: datetime) -> datetime:
        return _timezone_aware(value, "observation timestamp")


class ListingDetailMessage(_RunMessage):
    type: Literal["listing_detail"]
    parser_contract_version: Literal["olx.kz-2026-09-08.1"]
    observed_at: datetime
    listing: ListingDetailPayload

    @field_validator("observed_at")
    @classmethod
    def validate_observed_at(cls, value: datetime) -> datetime:
        return _timezone_aware(value, "observation timestamp")


class RunProgressMessage(_RunMessage):
    type: Literal["run_progress"]
    phase: Literal["search", "detail", "ingestion"]
    completed: int = Field(ge=0)
    total: int = Field(ge=0)


class RunCompletedMessage(_RunMessage):
    type: Literal["run_completed"]
    discovered_count: int = Field(ge=0)
    detail_count: int = Field(ge=0)


class RunFailedMessage(_RunMessage):
    type: Literal["run_failed"]
    error_code: CollectorErrorCode
    detail: str = Field(min_length=1, max_length=512)


class RunCancelledMessage(_RunMessage):
    type: Literal["run_cancelled"]


ClientMessage = Annotated[
    HelloMessage
    | PingMessage
    | RunStartedMessage
    | ListingSummaryMessage
    | ListingDetailMessage
    | RunProgressMessage
    | RunCompletedMessage
    | RunFailedMessage
    | RunCancelledMessage,
    Field(discriminator="type"),
]
_CLIENT_MESSAGE_ADAPTER: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)


class HelloAckMessage(_Message):
    type: Literal["hello_ack"]
    server_version: str = Field(min_length=1, max_length=32)


class PongMessage(_Message):
    type: Literal["pong"]


class SearchDefinition(_StrictModel):
    search_id: str = Field(min_length=1, max_length=64)
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("url")
    @classmethod
    def validate_search_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "www.olx.kz"
            or parsed.username
            or parsed.password
        ):
            raise ValueError("search URL must use the allowed OLX.kz origin")
        return value


class RunRequestedMessage(_RunMessage):
    type: Literal["run_requested"] = "run_requested"
    searches: tuple[SearchDefinition, ...] = Field(min_length=1, max_length=32)
    deadline: datetime
    max_detail_pages: int = Field(ge=1, le=200)
    navigation_timeout_ms: int = Field(ge=5_000, le=120_000)
    minimum_delay_ms: int = Field(ge=0, le=300_000)

    @field_validator("deadline")
    @classmethod
    def validate_deadline(cls, value: datetime) -> datetime:
        return _timezone_aware(value, "run deadline")


class CancelRunMessage(_RunMessage):
    type: Literal["cancel_run"] = "cancel_run"


class ListingDispositionMessage(_RunMessage):
    type: Literal["listing_disposition"] = "listing_disposition"
    reply_to: str = Field(min_length=1, max_length=MAX_REQUEST_ID_LENGTH)
    listing_id: str = Field(min_length=1, max_length=64)
    needs_detail: bool


class ListingAcceptedMessage(_RunMessage):
    type: Literal["listing_accepted"] = "listing_accepted"
    reply_to: str = Field(min_length=1, max_length=MAX_REQUEST_ID_LENGTH)
    listing_id: str = Field(min_length=1, max_length=64)
    is_new_listing: bool
    created_snapshot: bool
    price_changed: bool


ServerMessage = (
    HelloAckMessage
    | PongMessage
    | RunRequestedMessage
    | CancelRunMessage
    | ListingDispositionMessage
    | ListingAcceptedMessage
)


def parse_client_message(raw: str) -> ClientMessage:
    """Parse one untrusted client frame with strict type and field validation."""
    try:
        payload = json.loads(raw)
        return _CLIENT_MESSAGE_ADAPTER.validate_python(payload)
    except (json.JSONDecodeError, ValidationError) as error:
        raise SourceContractError("Chrome collector sent an invalid protocol message") from error


def serialize_server_message(message: ServerMessage) -> str:
    return message.model_dump_json(exclude_none=False)


def hello_ack(request_id: str, server_version: str) -> str:
    return serialize_server_message(
        HelloAckMessage(
            type="hello_ack",
            protocol_version=PROTOCOL_VERSION,
            request_id=request_id,
            server_version=server_version,
        )
    )


def pong(request_id: str) -> str:
    return serialize_server_message(
        PongMessage(type="pong", protocol_version=PROTOCOL_VERSION, request_id=request_id)
    )


def _validated_olx_listing_url(value: str) -> str:
    parsed = urlparse(value)
    if (
        parsed.scheme != "https"
        or parsed.hostname != "www.olx.kz"
        or parsed.username
        or parsed.password
        or not parsed.path.startswith("/d/obyavlenie/")
        or not parsed.path.endswith(".html")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("listing URL must be a canonical OLX.kz listing URL")
    return value


def _validated_olx_photo_url(value: str) -> str:
    parsed = urlparse(value)
    hostname = parsed.hostname
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("photo URL has an invalid port") from error
    if (
        parsed.scheme != "https"
        or hostname is None
        or not (hostname == _OLX_IMAGE_HOST or hostname.endswith(f".{_OLX_IMAGE_HOST}"))
        or parsed.username
        or parsed.password
        or port is not None
        or not parsed.path.startswith("/")
    ):
        raise ValueError("photo URL must use the approved OLX image CDN")
    return value


def _timezone_aware(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return value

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
from ai_laptop_hunter.infrastructure.olx.image_urls import validated_olx_photo_url

PROTOCOL_VERSION: Literal["2.0"] = "2.0"
COLLECTOR_CONTRACT_VERSION: Literal["summary-detail-plan-v1"] = "summary-detail-plan-v1"
COLLECTOR_BUILD_ID: Literal["cookie-fresh-collector-0.2.3-plan-v1"] = (
    "cookie-fresh-collector-0.2.3-plan-v1"
)
REQUIRED_CAPABILITIES = frozenset({"summary_phase", "ordered_detail_plan", "strict_detail_plan"})
OLX_PARSER_CONTRACT_VERSION: Literal["olx.kz-2026-09-08.1"] = "olx.kz-2026-09-08.1"
MAX_REQUEST_ID_LENGTH = 128

CollectorErrorCode = Literal[
    "desktop_unavailable",
    "authentication_failed",
    "protocol_incompatible",
    "navigation_timeout",
    "navigation_error",
    "tab_closed",
    "content_script_unavailable",
    "extension_unavailable",
    "access_denied",
    "captcha_required",
    "login_required",
    "selector_contract_changed",
    "listing_identity_mismatch",
    "malformed_response",
    "payload_rejected",
    "run_cancelled",
]
ExhaustionReason = Literal[
    "target_reached",
    "results_exhausted",
    "request_budget_exhausted",
]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Message(_StrictModel):
    protocol_version: Literal["2.0"]
    request_id: str = Field(min_length=1, max_length=MAX_REQUEST_ID_LENGTH)


class _RunMessage(_Message):
    run_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")


class HelloMessage(_Message):
    type: Literal["hello"]
    extension_id: str = Field(pattern=r"^[a-p]{32}$")
    client_version: Literal["0.2.3"]
    collector_contract_version: Literal["summary-detail-plan-v1"]
    client_build_id: Literal["cookie-fresh-collector-0.2.3-plan-v1"]
    capabilities: tuple[Literal["summary_phase", "ordered_detail_plan", "strict_detail_plan"], ...]
    token: SecretStr = Field(min_length=32, max_length=256)

    @field_validator("capabilities")
    @classmethod
    def validate_capabilities(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(REQUIRED_CAPABILITIES) or set(value) != REQUIRED_CAPABILITIES:
            raise ValueError("collector capabilities are incompatible")
        return value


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
        return None if value is None else validated_olx_photo_url(value)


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
        return tuple(validated_olx_photo_url(value) for value in values)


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


class SummaryPhaseCompleteMessage(_RunMessage):
    type: Literal["summary_phase_complete"]
    discovered_count: int = Field(ge=0)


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
    phase: Literal["summary", "detail", "ingestion"]
    discovered_count: int = Field(ge=0)
    planned_count: int = Field(ge=0)
    detail_count: int = Field(ge=0)
    processed_count: int = Field(ge=0)
    detail_budget: int = Field(ge=1, le=200)


class RunCompletedMessage(_RunMessage):
    type: Literal["run_completed"]
    discovered_count: int = Field(ge=0)
    planned_count: int = Field(ge=0)
    detail_count: int = Field(ge=0)
    processed_count: int = Field(ge=0, le=200)
    detail_budget: int = Field(ge=1, le=200)
    exhaustion_reason: ExhaustionReason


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
    | SummaryPhaseCompleteMessage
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
    searches: tuple[SearchDefinition, ...] = Field(min_length=1, max_length=1)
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


class SummaryAckMessage(_RunMessage):
    type: Literal["summary_ack"] = "summary_ack"
    reply_to: str = Field(min_length=1, max_length=MAX_REQUEST_ID_LENGTH)
    listing_id: str = Field(min_length=1, max_length=64)


class DetailPlanMessage(_RunMessage):
    type: Literal["detail_plan"] = "detail_plan"
    reply_to: str = Field(min_length=1, max_length=MAX_REQUEST_ID_LENGTH)
    listing_ids: tuple[str, ...] = Field(max_length=200)
    detail_budget: int = Field(ge=1, le=200)


class ListingAcceptedMessage(_RunMessage):
    type: Literal["listing_accepted"] = "listing_accepted"
    reply_to: str = Field(min_length=1, max_length=MAX_REQUEST_ID_LENGTH)
    listing_id: str = Field(min_length=1, max_length=64)
    is_new_listing: bool
    created_snapshot: bool
    price_changed: bool
    counts_toward_limit: bool


ServerMessage = (
    HelloAckMessage
    | PongMessage
    | RunRequestedMessage
    | CancelRunMessage
    | SummaryAckMessage
    | DetailPlanMessage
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


def _timezone_aware(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return value

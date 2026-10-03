import json
from typing import Any

import pytest
from pydantic import SecretStr

from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.infrastructure.collector.protocol import (
    HelloMessage,
    ListingDetailMessage,
    parse_client_message,
)


def test_parses_strict_hello_without_exposing_token() -> None:
    message = parse_client_message(
        json.dumps(
            {
                "type": "hello",
                "protocol_version": "2.1",
                "request_id": "request-1",
                "extension_id": "a" * 32,
                "client_version": "0.2.4",
                "collector_contract_version": "summary-detail-plan-v2",
                "client_build_id": "cookie-fresh-collector-0.2.4-plan-v2",
                "capabilities": ["summary_phase", "ordered_detail_plan", "multi_page_discovery",
                         "skippable_detail", "private_scope_verified", "separate_budgets"],
                "token": "secret-value-which-is-long-enough-123456",
            }
        )
    )

    assert isinstance(message, HelloMessage)
    assert isinstance(message.token, SecretStr)
    assert "secret-value" not in repr(message)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("protocol_version", "1.0"),
        ("protocol_version", "2.0"),
        ("client_version", "0.2.3"),
        ("collector_contract_version", "summary-detail-plan-v1"),
        ("client_build_id", "cookie-fresh-collector-0.2.3-plan-v1"),
        ("client_version", "0.2.0"),
        ("client_version", "0.2.1"),
        ("client_version", "0.2.2"),
        ("client_build_id", "hunter-collector-0.2.0-plan-v1"),
        ("client_build_id", "hunter-collector-0.2.1-plan-v1"),
        ("client_build_id", "hunter-collector-0.2.2-plan-v1"),
        ("collector_contract_version", "legacy"),
        ("client_build_id", "stale-worker"),
        ("capabilities", ["summary_phase", "ordered_detail_plan"]),
        ("unexpected", True),
    ],
)
def test_rejects_stale_or_incomplete_hello(field: str, value: object) -> None:
    payload: dict[str, object] = {
        "type": "hello", "protocol_version": "2.1", "request_id": "hello",
        "extension_id": "a" * 32, "client_version": "0.2.4",
        "collector_contract_version": "summary-detail-plan-v2",
        "client_build_id": "cookie-fresh-collector-0.2.4-plan-v2",
        "capabilities": ["summary_phase", "ordered_detail_plan", "multi_page_discovery",
                         "skippable_detail", "private_scope_verified", "separate_budgets"],
        "token": "x" * 32,
    }
    payload[field] = value
    with pytest.raises(SourceContractError):
        parse_client_message(json.dumps(payload))


def test_rejects_unknown_protocol_fields() -> None:
    with pytest.raises(SourceContractError):
        parse_client_message(
            json.dumps(
                {
                    "type": "ping",
                    "protocol_version": "2.1",
                    "request_id": "request-1",
                    "unexpected": True,
                }
            )
        )


@pytest.mark.parametrize(
    ("field", "value"),
    (("protocol_version", "1.0"), ("parser_contract_version", "olx.kz-2099-01-01.1")),
)
def test_rejects_uncoordinated_protocol_or_parser_upgrade(field: str, value: str) -> None:
    payload = {
        "type": "listing_summary",
        "protocol_version": "2.1",
        "request_id": "request-1",
        "run_id": "run-1",
        "search_id": "search-1",
        "parser_contract_version": "olx.kz-2026-10-03.1",
        "observed_at": "2026-09-07T12:00:00Z",
        "listing": {
            "listing_id": "example1",
            "listing_url": "https://www.olx.kz/d/obyavlenie/example-IDexample1.html",
            "title": "Example laptop",
            "price_text": "100 000 тг.",
            "location_date_text": "Алматы",
            "preview_image_url": None,
        },
    }
    payload[field] = value

    with pytest.raises(SourceContractError):
        parse_client_message(json.dumps(payload))


def test_accepts_only_observed_olx_cdn_photo_origins() -> None:
    payload: dict[str, Any] = {
        "type": "listing_detail",
        "protocol_version": "2.1",
        "request_id": "request-1",
        "run_id": "run-1",
        "parser_contract_version": "olx.kz-2026-10-03.1",
        "observed_at": "2026-09-08T08:00:00Z",
        "listing": {
            "listing_id": "example1",
            "listing_url": "https://www.olx.kz/d/obyavlenie/example-IDexample1.html",
            "title": "Example laptop",
            "price_text": None,
            "description": None,
            "published_at_text": None,
            "photo_urls": [
                "https://frankfurt.apollo.olxcdn.com/v1/files/example-KZ/image;s=1280x960"
            ],
        },
    }

    assert isinstance(parse_client_message(json.dumps(payload)), ListingDetailMessage)
    payload["listing"]["photo_urls"] = ["https://attacker.example/photo.jpg"]

    with pytest.raises(SourceContractError):
        parse_client_message(json.dumps(payload))


@pytest.mark.parametrize("code", [
    "protocol_incompatible", "listing_identity_mismatch", "malformed_response",
    "captcha_required", "access_denied", "login_required", "private_scope_unverified",
])
def test_detail_skip_cannot_hide_contract_or_access_failures(code: str) -> None:
    payload = {
        "type": "detail_skipped", "protocol_version": "2.1", "request_id": "skip",
        "run_id": "run", "listing_id": "fixture1", "reason": "navigation_unavailable",
        "result_code": code, "navigation_attempt_count": 3,
    }
    with pytest.raises(SourceContractError):
        parse_client_message(json.dumps(payload))


@pytest.mark.parametrize("field", ["private_active", "business_active", "all_active"])
def test_private_proof_requires_exclusively_selected_private_control(field: str) -> None:
    payload = {
        "type": "search_page_verified", "protocol_version": "2.1", "request_id": "page",
        "run_id": "run", "search_id": "notebooks", "page_number": 1,
        "page_url": "https://www.olx.kz/list/?search[private_business]=private",
        "private_active": True, "business_active": False, "all_active": False,
    }
    payload[field] = not payload[field]
    with pytest.raises(SourceContractError):
        parse_client_message(json.dumps(payload))


@pytest.mark.parametrize("attempts", [0, 4])
def test_navigation_attempts_cannot_escape_bounded_retry_policy(attempts: int) -> None:
    with pytest.raises(SourceContractError):
        parse_client_message(json.dumps({
            "type": "detail_attempt_started", "protocol_version": "2.1", "request_id": "attempt",
            "run_id": "run", "listing_id": "fixture1", "attempt_number": attempts,
        }))


@pytest.mark.parametrize(("field", "value"), [
    ("private_active", 1), ("business_active", 0), ("all_active", 0),
    ("private_active", "true"), ("business_active", "false"), ("all_active", None),
])
def test_private_page_proof_requires_literal_boolean_controls(field: str, value: object) -> None:
    payload: dict[str, object] = {
        "type": "search_page_verified", "protocol_version": "2.1", "request_id": "page",
        "run_id": "run", "search_id": "notebooks", "page_number": 1,
        "page_url": "https://www.olx.kz/list/?search[private_business]=private",
        "private_active": True, "business_active": False, "all_active": False,
    }
    payload[field] = value
    with pytest.raises(SourceContractError):
        parse_client_message(json.dumps(payload))

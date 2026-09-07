import json

import pytest
from pydantic import SecretStr

from ai_laptop_hunter.domain.errors import SourceContractError
from ai_laptop_hunter.infrastructure.collector.protocol import HelloMessage, parse_client_message


def test_parses_strict_hello_without_exposing_token() -> None:
    message = parse_client_message(
        json.dumps(
            {
                "type": "hello",
                "protocol_version": "1.0",
                "request_id": "request-1",
                "extension_id": "a" * 32,
                "client_version": "0.1.0",
                "token": "secret-value-which-is-long-enough-123456",
            }
        )
    )

    assert isinstance(message, HelloMessage)
    assert isinstance(message.token, SecretStr)
    assert "secret-value" not in repr(message)


def test_rejects_unknown_protocol_fields() -> None:
    with pytest.raises(SourceContractError):
        parse_client_message(
            json.dumps(
                {
                    "type": "ping",
                    "protocol_version": "1.0",
                    "request_id": "request-1",
                    "unexpected": True,
                }
            )
        )


@pytest.mark.parametrize(
    ("field", "value"),
    (("protocol_version", "1.1"), ("parser_contract_version", "olx.kz-2099-01-01.1")),
)
def test_rejects_uncoordinated_protocol_or_parser_upgrade(field: str, value: str) -> None:
    payload = {
        "type": "listing_summary",
        "protocol_version": "1.0",
        "request_id": "request-1",
        "run_id": "run-1",
        "search_id": "search-1",
        "parser_contract_version": "olx.kz-2026-09-07.1",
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

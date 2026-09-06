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

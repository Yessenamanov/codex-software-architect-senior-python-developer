import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from ai_laptop_hunter.infrastructure.collector.protocol import (
    PROTOCOL_VERSION,
    RunRequestedMessage,
    SearchDefinition,
)

SCHEMA_PATH = Path(__file__).parents[1] / "protocol" / "chrome_collector_v1.schema.json"


def test_language_neutral_collector_schema_is_valid_and_accepts_python_message() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    message = RunRequestedMessage(
        protocol_version=PROTOCOL_VERSION,
        request_id="request-one",
        run_id="run-one",
        searches=(
            SearchDefinition(search_id="gaming", url="https://www.olx.kz/list/q-rtx/"),
        ),
        deadline=datetime(2026, 9, 7, 12, 0, tzinfo=UTC),
        max_detail_pages=25,
        navigation_timeout_ms=30_000,
        minimum_delay_ms=2_000,
    )

    validator.validate(message.model_dump(mode="json"))


def test_language_neutral_collector_schema_rejects_unknown_fields() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    invalid = {
        "type": "pong",
        "protocol_version": "1.0",
        "request_id": "request-one",
        "unexpected": True,
    }

    with pytest.raises(ValidationError):
        Draft202012Validator(schema).validate(invalid)

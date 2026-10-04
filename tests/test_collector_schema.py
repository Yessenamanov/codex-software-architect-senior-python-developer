import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from pydantic import BaseModel

from ai_laptop_hunter.infrastructure.collector.protocol import (
    COLLECTOR_BUILD_ID,
    COLLECTOR_CONTRACT_VERSION,
    OLX_PARSER_CONTRACT_VERSION,
    PROTOCOL_VERSION,
    HelloMessage,
    RunRequestedMessage,
    SearchDefinition,
)

SCHEMA_PATH = Path(__file__).parents[1] / "protocol" / "chrome_collector_v2.schema.json"


def test_language_neutral_collector_schema_is_valid_and_accepts_python_message() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    message = RunRequestedMessage(
        protocol_version=PROTOCOL_VERSION,
        request_id="request-one",
        run_id="run-one",
        searches=(
            SearchDefinition(
                search_id="gaming",
                url="https://www.olx.kz/list/q-rtx/?search%5Bprivate_business%5D=private",
            ),
        ),
        deadline=datetime(2026, 9, 7, 12, 0, tzinfo=UTC),
        target_processed_count=25,
        max_detail_attempts=52,
        max_search_pages=5,
        backfill_start_page=2,
        navigation_timeout_ms=30_000,
        inter_detail_delay_ms=3_000,
    )

    validator.validate(message.model_dump(mode="json"))


def test_language_neutral_collector_schema_rejects_unknown_fields() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    invalid = {
        "type": "pong",
        "protocol_version": "2.0",
        "request_id": "request-one",
        "unexpected": True,
    }

    with pytest.raises(ValidationError):
        Draft202012Validator(schema).validate(invalid)


def test_protocol_and_parser_versions_are_synchronized_across_languages() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    typescript_protocol = Path("extension/chrome/src/protocol.ts").read_text(encoding="utf-8")
    typescript_parser = Path("extension/chrome/src/olx_extractor.ts").read_text(encoding="utf-8")

    protocol_match = re.search(r'PROTOCOL_VERSION = "([^"]+)"', typescript_protocol)
    parser_match = re.search(r'OLX_PARSER_CONTRACT_VERSION = "([^"]+)"', typescript_parser)

    assert protocol_match is not None
    assert parser_match is not None
    assert protocol_match.group(1) == PROTOCOL_VERSION
    assert parser_match.group(1) == OLX_PARSER_CONTRACT_VERSION
    assert (
        schema["$defs"]["HelloMessage"]["properties"]["protocol_version"]["const"]
        == PROTOCOL_VERSION
    )
    summary_contract = schema["$defs"]["ListingSummaryMessage"]["properties"]
    detail_contract = schema["$defs"]["ListingDetailMessage"]["properties"]
    assert summary_contract["parser_contract_version"]["const"] == OLX_PARSER_CONTRACT_VERSION
    assert detail_contract["parser_contract_version"]["const"] == OLX_PARSER_CONTRACT_VERSION


def test_current_collector_identities_match_every_shipped_contract() -> None:
    root = Path(__file__).parents[1]
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    typescript_protocol = (root / "extension/chrome/src/protocol.ts").read_text(
        encoding="utf-8"
    )
    typescript_parser = (root / "extension/chrome/src/olx_extractor.ts").read_text(
        encoding="utf-8"
    )
    package = json.loads((root / "extension/chrome/package.json").read_text(encoding="utf-8"))
    manifest = json.loads(
        (root / "extension/chrome/static/manifest.json").read_text(encoding="utf-8")
    )
    hello = schema["$defs"]["HelloMessage"]["properties"]
    client_version = re.search(r'CLIENT_VERSION = "([^\"]+)"', typescript_protocol)
    contract_version = re.search(
        r'COLLECTOR_CONTRACT_VERSION = "([^\"]+)"', typescript_protocol
    )
    build_id = re.search(r'COLLECTOR_BUILD_ID = "([^\"]+)"', typescript_protocol)
    parser_version = re.search(
        r'OLX_PARSER_CONTRACT_VERSION = "([^\"]+)"', typescript_parser
    )

    assert client_version is not None
    assert contract_version is not None
    assert build_id is not None
    assert parser_version is not None
    assert package["version"] == manifest["version"] == client_version.group(1) == "0.2.4"
    assert _literal_value(HelloMessage, "client_version") == hello["client_version"]["const"]
    assert _literal_value(HelloMessage, "client_version") == client_version.group(1)
    assert (
        _literal_value(HelloMessage, "collector_contract_version")
        == hello["collector_contract_version"]["const"]
        == COLLECTOR_CONTRACT_VERSION
        == contract_version.group(1)
        == "summary-detail-plan-v2"
    )
    assert (
        _literal_value(HelloMessage, "client_build_id")
        == hello["client_build_id"]["const"]
        == COLLECTOR_BUILD_ID
        == build_id.group(1)
        == "cookie-fresh-collector-0.2.4-plan-v2"
    )
    assert parser_version.group(1) == OLX_PARSER_CONTRACT_VERSION == "olx.kz-2026-10-03.1"
    assert PROTOCOL_VERSION == hello["protocol_version"]["const"] == "2.1"
    assert (root / "src/ai_laptop_hunter/__about__.py").read_text(
        encoding="utf-8"
    ).split("__version__ = ", 1)[1].splitlines()[0] == '"0.2.3"'


def _literal_value(model: type[BaseModel], field_name: str) -> str:
    annotation = model.model_fields[field_name].annotation
    value = get_args(annotation)[0]
    assert isinstance(value, str)
    return value

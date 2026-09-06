"""Load a developer-curated knowledge base from a versioned JSON document."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.domain.knowledge import KnowledgeBase, LaptopKnowledge


def load_knowledge_base(path: Path) -> KnowledgeBase:
    """Load and validate a read-only knowledge base file."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        schema_version = _required_text(payload, "schema_version")
        raw_records = payload["records"]
        if not isinstance(raw_records, list):
            raise ValueError("records")
        records = tuple(_parse_record(raw_record) for raw_record in raw_records)
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise ConfigurationError(f"Invalid knowledge base: {path}") from error
    _validate_unique_aliases(records)
    return KnowledgeBase(schema_version=schema_version, records=records)


def _parse_record(payload: Any) -> LaptopKnowledge:
    if not isinstance(payload, dict):
        raise ValueError("record")
    aliases = payload["aliases"]
    if (
        not isinstance(aliases, list)
        or not aliases
        or not all(isinstance(alias, str) and alias.strip() for alias in aliases)
    ):
        raise ValueError("aliases")
    liquidity_label = payload.get("liquidity_label")
    if liquidity_label is not None and (
        not isinstance(liquidity_label, str) or not liquidity_label.strip()
    ):
        raise ValueError("liquidity_label")
    return LaptopKnowledge(
        manufacturer=_required_text(payload, "manufacturer"),
        product_line=_required_text(payload, "product_line"),
        model=_required_text(payload, "model"),
        aliases=tuple(aliases),
        liquidity_label=liquidity_label,
    )


def _required_text(payload: dict[str, Any], key: str) -> str:
    value = payload[key]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(key)
    return value


def _validate_unique_aliases(records: tuple[LaptopKnowledge, ...]) -> None:
    aliases = [alias.casefold().strip() for record in records for alias in record.aliases]
    if len(aliases) != len(set(aliases)):
        raise ConfigurationError("Knowledge base contains duplicate aliases")

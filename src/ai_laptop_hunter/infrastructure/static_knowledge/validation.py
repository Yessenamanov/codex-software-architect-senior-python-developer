"""Strict JSON primitives shared by versioned static knowledge loaders."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

from ai_laptop_hunter.domain.errors import ConfigurationError
from ai_laptop_hunter.domain.hardware import FrozenObject, JsonValue, normalized_alias


def read_document(path: Path, label: str) -> dict[str, Any]:
    def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    try:
        payload = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        return object_at(payload, label)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
        raise ConfigurationError(f"Invalid {label}: {path}: {error}") from error


def object_at(value: Any, location: str, keys: set[str] | None = None) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{location} must be an object")
    if keys is not None and value.keys() != keys:
        raise ValueError(
            f"{location} keys differ: missing={sorted(keys - value.keys())}, "
            f"unknown={sorted(value.keys() - keys)}"
        )
    return value


def text_at(value: Any, location: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{location} must be non-empty text")
    return value.strip()


def integer_at(value: Any, location: str, minimum: int = 0, maximum: int | None = None) -> int:
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{location} must be an integer in {minimum}..{maximum}")
    return value


def number_at(value: Any, location: str, minimum: float = 0, maximum: float | None = None) -> float:
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError(f"{location} must be a finite number")
    if value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{location} must be in {minimum}..{maximum}")
    return float(value)


def boolean_at(value: Any, location: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{location} must be a boolean")
    return value


def list_at(value: Any, location: str) -> list[Any]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{location} must be a non-empty list")
    return value


def texts_at(value: Any, location: str) -> tuple[str, ...]:
    values = tuple(
        text_at(item, f"{location}[{index}]") for index, item in enumerate(list_at(value, location))
    )
    if len({normalized_alias(item) for item in values}) != len(values):
        raise ValueError(f"{location} contains duplicate normalized values")
    return values


def frozen(value: Any) -> JsonValue:
    if isinstance(value, dict):
        result: FrozenObject = MappingProxyType({key: frozen(item) for key, item in value.items()})
        return result
    if isinstance(value, list):
        return tuple(frozen(item) for item in value)
    if value is None or type(value) in (str, int, float, bool):
        return cast(JsonValue, value)
    raise ValueError("unsupported JSON value")


def frozen_object(value: Mapping[str, Any]) -> FrozenObject:
    result = frozen(dict(value))
    assert isinstance(result, Mapping)
    return result

"""Validated, idempotent import of user-provided historical seed deals."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ai_laptop_hunter.infrastructure.repositories.deals import DealDraft, SQLiteDealRepository


@dataclass(frozen=True, slots=True)
class SeedImportResult:
    imported: int
    skipped_existing: int


class SeedDealImporter:
    """Load reviewed seed facts without interpreting them as live market prices."""

    def __init__(self, repository: SQLiteDealRepository, source_path: Path) -> None:
        self._repository = repository
        self._source_path = source_path

    def import_all(self, at: datetime) -> SeedImportResult:
        payload = _read_payload(self._source_path)
        schema_version = _required_text(payload, "schema_version")
        currency = _required_text(payload, "currency_code")
        deals = payload.get("deals")
        if schema_version != "1" or not isinstance(deals, list):
            raise ValueError("Unsupported seed deal schema")
        prepared: list[tuple[str, DealDraft]] = []
        seen_ids: set[str] = set()
        for raw in deals:
            if not isinstance(raw, dict):
                raise ValueError("Seed deal must be a JSON object")
            seed_id = _required_text(raw, "seed_id")
            if seed_id in seen_ids:
                raise ValueError(f"Duplicate seed deal identifier: {seed_id}")
            seen_ids.add(seed_id)
            prepared.append((f"seed-deals:v{schema_version}:{seed_id}", _draft(raw, currency)))

        imported = 0
        skipped = 0
        for import_key, draft in prepared:
            created = self._repository.create(
                draft,
                at,
                import_key=import_key,
                import_source=self._source_path.name,
            )
            if created is None:
                skipped += 1
            else:
                imported += 1
        return SeedImportResult(imported, skipped)


def _read_payload(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot read seed deals: {path}") from error
    if not isinstance(payload, dict):
        raise ValueError("Seed deal root must be a JSON object")
    return payload


def _draft(raw: dict[str, Any], currency: str) -> DealDraft:
    repair = _optional_non_negative_int(raw, "repair_cost_minor") or 0
    upgrade = _optional_non_negative_int(raw, "upgrade_cost_minor") or 0
    other = _optional_non_negative_int(raw, "other_cost_minor") or 0
    return DealDraft(
        model=_required_text(raw, "model"),
        asking_price_minor=_optional_non_negative_int(raw, "asking_price_minor"),
        purchase_price_minor=_optional_non_negative_int(raw, "purchase_price_minor"),
        sale_price_minor=_optional_non_negative_int(raw, "sale_price_minor"),
        status=_required_text(raw, "status"),
        comment=_optional_text(raw, "notes"),
        currency_code=currency,
        additional_cost_minor=repair + upgrade + other,
        negotiation_notes=_optional_text(raw, "notes"),
        manufacturer=_optional_text(raw, "manufacturer"),
        cpu=_optional_text(raw, "cpu"),
        ram_gb=_optional_non_negative_int(raw, "ram_gb"),
        ssd_gb=_optional_non_negative_int(raw, "ssd_gb"),
    )


def _required_text(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Seed deal field is missing or invalid: {key}")
    return value.strip()


def _optional_text(payload: dict[str, Any], key: str) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Seed deal field is invalid: {key}")
    return value.strip() or None


def _optional_non_negative_int(payload: dict[str, Any], key: str) -> int | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"Seed deal field is invalid: {key}")
    return value

"""Transactional storage for user-recorded purchases, outcomes, costs, and negotiation facts."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from ai_laptop_hunter.domain.errors import PersistenceError


@dataclass(frozen=True, slots=True)
class DealDraft:
    model: str
    asking_price_minor: int | None
    purchase_price_minor: int | None
    sale_price_minor: int | None
    status: str
    comment: str | None
    currency_code: str = "KZT"
    additional_cost_minor: int = 0
    first_offer_minor: int | None = None
    counter_offer_minor: int | None = None
    negotiation_notes: str | None = None
    manufacturer: str | None = None
    cpu: str | None = None
    ram_gb: int | None = None
    ssd_gb: int | None = None


@dataclass(frozen=True, slots=True)
class DealListItem:
    id: int
    model: str
    asking_price_minor: int | None
    purchase_price_minor: int | None
    sale_price_minor: int | None
    additional_cost_minor: int
    status: str
    comment: str | None
    created_at: str


class SQLiteDealRepository:
    """Keep actual outcomes separate from estimated price intelligence."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def create(
        self,
        draft: DealDraft,
        at: datetime,
        *,
        import_key: str | None = None,
        import_source: str | None = None,
    ) -> int | None:
        """Create one record, or return ``None`` when an import key already exists."""
        _validate_draft(draft)
        if import_key is not None and not import_key.strip():
            raise ValueError("Import key must not be blank")
        timestamp = _timestamp(at)
        try:
            with self._connection:
                if import_key is not None and self._import_exists(import_key):
                    return None
                cursor = self._connection.execute(
                    """
                    INSERT INTO deals (
                        manufacturer, model, cpu, ram_gb, ssd_gb, asking_price_minor,
                        purchase_price_minor, sale_price_minor, currency_code, status, comment,
                        created_at, updated_at, import_key, import_source
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        draft.manufacturer, draft.model.strip(), draft.cpu, draft.ram_gb, draft.ssd_gb,
                        draft.asking_price_minor, draft.purchase_price_minor, draft.sale_price_minor,
                        draft.currency_code, draft.status, draft.comment, timestamp, timestamp,
                        import_key, import_source,
                    ),
                )
                deal_id = int(cursor.lastrowid)
                if draft.additional_cost_minor:
                    self._connection.execute(
                        """
                        INSERT INTO deal_costs (deal_id, cost_type, amount_minor, currency_code, note, incurred_at)
                        VALUES (?, 'other', ?, ?, 'Combined user-recorded additional cost', ?)
                        """,
                        (deal_id, draft.additional_cost_minor, draft.currency_code, timestamp),
                    )
                if draft.asking_price_minor is not None:
                    self._connection.execute(
                        """
                        INSERT INTO negotiations (
                            deal_id, listing_price_minor, first_offer_minor, counter_offer_minor,
                            final_purchase_price_minor, currency_code, negotiation_notes, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (deal_id, draft.asking_price_minor, draft.first_offer_minor, draft.counter_offer_minor,
                         draft.purchase_price_minor, draft.currency_code, draft.negotiation_notes, timestamp, timestamp),
                    )
                return deal_id
        except sqlite3.Error as error:
            raise PersistenceError("Unable to save deal history") from error

    def _import_exists(self, import_key: str) -> bool:
        return self._connection.execute(
            "SELECT 1 FROM deals WHERE import_key = ?", (import_key,)
        ).fetchone() is not None

    def list_deals(self) -> list[DealListItem]:
        rows = self._connection.execute(
            """
            SELECT d.id, d.model, d.asking_price_minor, d.purchase_price_minor, d.sale_price_minor,
                   COALESCE((SELECT SUM(amount_minor) FROM deal_costs c WHERE c.deal_id = d.id), 0),
                   d.status, d.comment, d.created_at
            FROM deals d ORDER BY d.created_at DESC, d.id DESC
            """
        ).fetchall()
        return [DealListItem(int(row[0]), str(row[1]), row[2], row[3], row[4], int(row[5]), str(row[6]), row[7], str(row[8])) for row in rows]


def _validate_draft(draft: DealDraft) -> None:
    if not draft.model.strip() or draft.status not in {"open", "held", "closed_sold", "closed_lost"}:
        raise ValueError("Deal has invalid required values")
    values = (
        draft.asking_price_minor,
        draft.purchase_price_minor,
        draft.sale_price_minor,
        draft.additional_cost_minor,
        draft.first_offer_minor,
        draft.counter_offer_minor,
        draft.ssd_gb,
    )
    if any(value is not None and value < 0 for value in values):
        raise ValueError("Deal monetary values must not be negative")
    if draft.ram_gb is not None and draft.ram_gb <= 0:
        raise ValueError("RAM must be positive when known")


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("Deal timestamp must include a timezone")
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")

"""One snapshot SELECT of immutable human events and their exact frozen evaluations."""

from __future__ import annotations

import sqlite3

from ai_laptop_hunter.application.personalization_health import ShadowHumanRow
from ai_laptop_hunter.domain.personalization import HumanLearningRow


class SQLitePersonalizationRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def labelled_shadow_rows(self, artifact_id: str) -> tuple[ShadowHumanRow, ...]:
        # One snapshot, immutable sources only; timestamp ordering is normalized by the evaluator.
        # A SELECT must not commit the caller's pending transaction.
        rows = self._connection.execute(
            """SELECT p.artifact_id, p.deal_evaluation_id, p.listing_id,
                      p.predicted_class, p.predicted_at, h.id, h.label, h.labelled_at
               FROM personalization_shadow_predictions AS p
               JOIN listing_label_events AS h
                 ON h.deal_evaluation_id = p.deal_evaluation_id
                AND h.listing_id = p.listing_id
               WHERE p.artifact_id = ?""",
            (artifact_id,),
        ).fetchall()
        return tuple(ShadowHumanRow(*row) for row in rows)

    def learning_rows(self) -> tuple[HumanLearningRow, ...]:
        # LEFT JOIN preserves missing links so the builder can fail closed on broken invariants.
        # No transaction context: a read must never commit a caller's pending writes.
        rows = self._connection.execute(
            """SELECT h.id, h.listing_id, h.label, h.labelled_at, h.deal_evaluation_id,
                      e.listing_id, b.evaluated_at, e.eligible,
                      CASE WHEN e.id IS NULL THEN NULL ELSE json_object(
                          'asking_price_minor', e.asking_price_minor,
                          'quick_sale_low_minor', e.quick_sale_low_minor,
                          'quick_sale_base_minor', e.quick_sale_base_minor,
                          'quick_sale_high_minor', e.quick_sale_high_minor,
                          'baseline_reserve_minor', e.baseline_reserve_minor,
                          'unit_repair_reserve_minor', e.unit_repair_reserve_minor,
                          'charger_accessory_reserve_minor', e.charger_accessory_reserve_minor,
                          'known_extra_costs_minor', e.known_extra_costs_minor,
                          'all_in_cost_minor', e.all_in_cost_minor,
                          'margin_low_minor', e.margin_low_minor,
                          'margin_base_minor', e.margin_base_minor,
                          'margin_high_minor', e.margin_high_minor,
                          'liquidity', e.liquidity,
                          'market_confidence', e.market_confidence,
                          'evidence_confidence', e.evidence_confidence,
                          'condition_confidence', e.condition_confidence,
                          'final_confidence', e.final_confidence,
                          'condition_risk', e.condition_risk,
                          'seller_risk', e.seller_risk
                      ) END, e.provenance_json
               FROM listing_label_events AS h
               LEFT JOIN deal_evaluations AS e ON e.id = h.deal_evaluation_id
               LEFT JOIN deal_evaluation_batches AS b ON b.id = e.batch_id"""
        ).fetchall()
        return tuple(HumanLearningRow(*row) for row in rows)

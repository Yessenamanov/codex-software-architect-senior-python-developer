"""Exact artifact/evaluation/listing prospective joins, normalized relabels, read-only reports."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from test_deal_evaluation_persistence import NOW
from test_personalization_dataset import _evaluation_id, _event
from test_personalization_dataset import database as database  # noqa: F401
from test_shadow_personalization import _snapshot

from ai_laptop_hunter.application.personalization_health import (
    EvaluateProspectiveShadowHealth,
    ShadowHumanRow,
)
from ai_laptop_hunter.application.personalization_metrics import evaluate_personalization
from ai_laptop_hunter.application.personalization_model import PersonalizationPrediction
from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.personalization import ListingLabel, TargetDistribution
from ai_laptop_hunter.infrastructure.repositories.personalization import (
    SQLitePersonalizationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.shadow_predictions import (
    SQLiteShadowPredictionRepository,
)

ARTIFACT_ID = "a" * 64


def _shadow(
    connection: sqlite3.Connection,
    *,
    artifact_id: str = ARTIFACT_ID,
    listing: str = "target",
    predicted_at: datetime = NOW,
    label: ListingLabel = ListingLabel.HOT,
) -> None:
    repository = SQLiteShadowPredictionRepository(connection)
    evaluation = next(
        item for item in repository.pending_current(artifact_id) if item.listing_id == listing
    )
    probabilities = tuple(float(item == label) for item in ListingLabel)
    assert repository.append(
        evaluation, artifact_id, PersonalizationPrediction(probabilities, label), predicted_at
    )


def test_health_reuses_canonical_metrics_exact_join_relabels_once_read_only(
    database: sqlite3.Connection,
) -> None:
    _shadow(database)
    _shadow(database, artifact_id="b" * 64, label=ListingLabel.BAD)
    repository = SQLitePersonalizationRepository(database)
    before = _snapshot(database)
    writes = database.total_changes
    statements: list[str] = []
    database.set_trace_callback(statements.append)
    report = EvaluateProspectiveShadowHealth(repository).execute(
        artifact_id=ARTIFACT_ID, cutoff=NOW + timedelta(days=4)
    )
    database.set_trace_callback(None)
    assert report.usable_labelled_count == 1
    assert report.human_target_distribution == TargetDistribution(bad=1)
    assert report.metrics == evaluate_personalization((ListingLabel.BAD,), (ListingLabel.HOT,))
    assert report.metrics is not None
    assert report.metrics.catastrophic_disagreement_count == 1
    assert report.metrics.catastrophic_disagreement_rate == 1
    assert report.metrics.mean_absolute_ordinal_distance == 3
    relabelled = EvaluateProspectiveShadowHealth(repository).execute(
        artifact_id=ARTIFACT_ID, cutoff=NOW + timedelta(days=5)
    )
    assert relabelled.usable_labelled_count == 1
    assert relabelled.human_target_distribution == TargetDistribution(hot=1)
    assert relabelled.metrics == evaluate_personalization((ListingLabel.HOT,), (ListingLabel.HOT,))
    assert database.total_changes == writes
    assert _snapshot(database) == before
    assert len(statements) == 1 and statements[0].lstrip().startswith("SELECT")
    for mutable in ("advertisements", "market_summaries", "sellers", "band"):
        assert mutable not in statements[0]
    assert "h.deal_evaluation_id = p.deal_evaluation_id" in statements[0]
    assert "h.listing_id = p.listing_id" in statements[0]


@pytest.mark.parametrize("predicted_day,count", [(0, 1), (5, 1), (6, 0)])
def test_human_before_equal_after_prediction(
    database: sqlite3.Connection, predicted_day: int, count: int
) -> None:
    _shadow(database, predicted_at=NOW + timedelta(days=predicted_day))
    report = EvaluateProspectiveShadowHealth(SQLitePersonalizationRepository(database)).execute(
        artifact_id=ARTIFACT_ID, cutoff=NOW + timedelta(days=10)
    )
    assert report.usable_labelled_count == count
    assert (report.metrics is None) == (count == 0)


def test_prediction_and_human_after_report_cutoff_excluded(database: sqlite3.Connection) -> None:
    _shadow(database, predicted_at=NOW + timedelta(days=6))
    _event(database, "target", "bad", NOW + timedelta(days=7))
    service = EvaluateProspectiveShadowHealth(SQLitePersonalizationRepository(database))
    report = service.execute(artifact_id=ARTIFACT_ID, cutoff=NOW + timedelta(days=5))
    assert report.usable_labelled_count == 0
    assert report.metrics is None
    report = service.execute(artifact_id=ARTIFACT_ID, cutoff=NOW + timedelta(days=7))
    assert report.usable_labelled_count == 1
    assert report.human_target_distribution == TargetDistribution(bad=1)


def test_same_time_relabel_uses_event_id_after_timezone_normalization(
    database: sqlite3.Connection,
) -> None:
    _shadow(database)
    timestamp = NOW + timedelta(days=6)
    _event(database, "target", "bad", timestamp.astimezone(timezone(timedelta(hours=5))))
    _event(database, "target", "ordinary", timestamp.astimezone(timezone(timedelta(hours=-4))))
    report = EvaluateProspectiveShadowHealth(SQLitePersonalizationRepository(database)).execute(
        artifact_id=ARTIFACT_ID, cutoff=timestamp
    )
    assert report.usable_labelled_count == 1
    assert report.human_target_distribution == TargetDistribution(ordinary=1)


def test_other_artifact_unlabelled_and_other_evaluation_never_supply_truth(
    database: sqlite3.Connection,
) -> None:
    _shadow(database, listing="unlabelled")
    _shadow(database, artifact_id="b" * 64)
    # A new immutable evaluation for the same listing receives a HUMAN event; it must
    # not label the old prediction. No mutable feature join participates in the report.
    from test_deal_evaluation_persistence import _service

    database.execute(
        "UPDATE market_summaries SET asking_price_minor = asking_price_minor + 1 "
        "WHERE listing_id = 'unlabelled'"
    )
    database.commit()
    assert _service(database).execute(enabled_cities=("Экибастуз",), as_of=NOW + timedelta(days=6))
    _event(database, "unlabelled", "bad", NOW + timedelta(days=7))
    new_id = _evaluation_id(database, "unlabelled")
    old_id = database.execute(
        "SELECT deal_evaluation_id FROM personalization_shadow_predictions WHERE artifact_id = ?",
        (ARTIFACT_ID,),
    ).fetchone()[0]
    assert new_id != old_id
    report = EvaluateProspectiveShadowHealth(SQLitePersonalizationRepository(database)).execute(
        artifact_id=ARTIFACT_ID, cutoff=NOW + timedelta(days=10)
    )
    assert report.usable_labelled_count == 0
    assert report.human_target_distribution == TargetDistribution()
    assert report.metrics is None


def test_health_read_does_not_commit_pending_caller_write(database: sqlite3.Connection) -> None:
    _shadow(database)
    database.execute(
        "UPDATE advertisements SET title = 'pending local edit' WHERE listing_id='target'"
    )
    assert database.in_transaction
    EvaluateProspectiveShadowHealth(SQLitePersonalizationRepository(database)).execute(
        artifact_id=ARTIFACT_ID, cutoff=NOW + timedelta(days=10)
    )
    assert database.in_transaction
    database.rollback()


class _Rows:
    def __init__(self, rows: tuple[ShadowHumanRow, ...]) -> None:
        self.rows = rows

    def labelled_shadow_rows(self, artifact_id: str) -> tuple[ShadowHumanRow, ...]:
        return self.rows


def test_health_deterministic_input_order_and_foreign_artifact_filter() -> None:
    first = ShadowHumanRow(
        ARTIFACT_ID, 100, "listing", "bad", NOW.isoformat(), 1, "hot", NOW.isoformat()
    )
    latest = replace(first, human_label_event_id=2, label="bad")
    other = replace(first, artifact_id="b" * 64, human_label_event_id=3)
    reports = [
        EvaluateProspectiveShadowHealth(_Rows(rows)).execute(artifact_id=ARTIFACT_ID, cutoff=NOW)
        for rows in ((first, latest, other), (other, latest, first))
    ]
    assert reports[0] == reports[1]
    assert reports[0].usable_labelled_count == 1
    assert reports[0].human_target_distribution == TargetDistribution(bad=1)


@pytest.mark.parametrize(
    "field,value",
    [
        ("predicted_at", "invalid"),
        ("labelled_at", "2026-10-02T00:00:00"),
    ],
)
def test_invalid_immutable_time_fails_closed(field: str, value: str) -> None:
    row = ShadowHumanRow(
        ARTIFACT_ID, 1, "listing", "hot", NOW.isoformat(), 1, "bad", NOW.isoformat()
    )
    row = (
        replace(row, predicted_at=value)
        if field == "predicted_at"
        else replace(row, labelled_at=value)
    )
    with pytest.raises(PersistenceError):
        EvaluateProspectiveShadowHealth(_Rows((row,))).execute(artifact_id=ARTIFACT_ID, cutoff=NOW)

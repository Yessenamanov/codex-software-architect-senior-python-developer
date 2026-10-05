import json
import os
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from test_deal_evaluation_persistence import (
    NOW,
    _condition_analysis,
    _insert,
    _link_seller,
    _service,
    _setup,
)

from ai_laptop_hunter.domain.errors import PersistenceError
from ai_laptop_hunter.domain.observations import ListingObservation
from ai_laptop_hunter.infrastructure.repositories.deal_evaluations import (
    SQLiteDealEvaluationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.evaluation_currentness import (
    same_material_listing_facts,
)
from ai_laptop_hunter.infrastructure.repositories.listings import SQLiteListingRepository
from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
    LabelReason,
    ListingLabel,
    SQLiteRatingFeedbackRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


def test_feedback_keeps_events_and_uses_latest_label_for_progress(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    _insert(connection, "first", price=100_000, detail=True)
    _insert(connection, "second", price=100_000, detail=True)
    _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
    evaluation_id = int(
        connection.execute("SELECT id FROM deal_evaluations WHERE listing_id = 'first'").fetchone()[
            0
        ]
    )
    repository = SQLiteRatingFeedbackRepository(connection)

    repository.record(
        "first",
        evaluation_id,
        ListingLabel.POTENTIAL,
        LabelReason.PRICE,
        "Сначала показалось интересным",
        labelled_at=datetime(2026, 9, 1, tzinfo=UTC),
    )
    repository.record(
        "first",
        evaluation_id,
        ListingLabel.HOT,
        LabelReason.HARDWARE,
        "Проверил характеристики",
        labelled_at=datetime(2026, 9, 2, tzinfo=UTC),
    )

    items = {item.listing_id: item for item in repository.list_candidates()}
    progress = repository.progress()
    event_count = connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone()[0]
    connection.close()

    assert items["first"].label is ListingLabel.HOT
    assert items["first"].reason is LabelReason.HARDWARE
    assert items["first"].notes == "Проверил характеристики"
    assert items["second"].label is None
    assert progress.eligible_total == 2
    assert progress.labelled_total == 1
    assert (progress.hot, progress.potential, progress.ordinary, progress.bad) == (1, 0, 0, 0)
    assert event_count == 2


def test_previous_rating_confirmation_appends_to_current_evaluation(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "confirm-previous.sqlite3")
    try:
        previous_evaluation_id = _prepare(connection)
        repository = SQLiteRatingFeedbackRepository(connection)
        repository.record(
            "target", previous_evaluation_id, ListingLabel.POTENTIAL,
            LabelReason.HARDWARE, "Проверить состояние", labelled_at=NOW,
        )
        previous_event_id = int(
            connection.execute("SELECT MAX(id) FROM listing_label_events").fetchone()[0]
        )
        current_evaluation_id = _append_test_evaluation(connection, "bad")
        item = next(row for row in repository.list_candidates() if row.listing_id == "target")
        assert item.can_label and item.can_confirm_previous_rating
        assert item.human_label_event_id == previous_event_id
        assert item.label is ListingLabel.POTENTIAL and item.reason is LabelReason.HARDWARE

        repository.confirm_previous_rating("target", current_evaluation_id, previous_event_id)

        assert connection.execute(
            "SELECT id, label, reason_code, notes, deal_evaluation_id "
            "FROM listing_label_events ORDER BY id"
        ).fetchall() == [
            (
                previous_event_id,
                "potential",
                "hardware",
                "Проверить состояние",
                previous_evaluation_id,
            ),
            (
                previous_event_id + 1,
                "potential",
                "hardware",
                "Проверить состояние",
                current_evaluation_id,
            ),
        ]
        updated = next(row for row in repository.list_candidates() if row.listing_id == "target")
        assert not updated.can_confirm_previous_rating
    finally:
        connection.close()


def test_previous_rating_confirmation_fails_closed_after_snapshot_change(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "confirm-changed-source.sqlite3")
    try:
        previous_evaluation_id = _prepare(connection)
        repository = SQLiteRatingFeedbackRepository(connection)
        repository.record("target", previous_evaluation_id, ListingLabel.BAD, LabelReason.PRICE)
        previous_event_id = int(
            connection.execute("SELECT MAX(id) FROM listing_label_events").fetchone()[0]
        )
        provenance = json.loads(
            connection.execute(
                "SELECT provenance_json FROM deal_evaluations WHERE id = ?",
                (previous_evaluation_id,),
            ).fetchone()[0]
        )
        snapshot_id = connection.execute(
            """INSERT INTO listing_snapshots (
                   listing_id, observed_at, content_hash, title, description, photo_urls_json
               ) VALUES (
                   'target', ?, 'changed-source', 'Changed title', 'Changed description', '[]'
               )""",
            (NOW.isoformat(),),
        ).lastrowid
        connection.execute(
            "UPDATE advertisements SET title = 'Changed title', "
            "description = 'Changed description', "
            "current_snapshot_id = ? WHERE listing_id = 'target'",
            (snapshot_id,),
        )
        connection.commit()
        provenance["evaluation_evidence"]["candidate"]["snapshot_id"] = snapshot_id
        provenance["evaluation_evidence"]["condition"]["analyzer_version"] = None
        provenance["evaluation_evidence"]["condition"]["source_sha256"] = None
        current_evaluation_id = _append_test_evaluation(
            connection, "ordinary", provenance=json.dumps(provenance)
        )
        item = next(row for row in repository.list_candidates() if row.listing_id == "target")
        assert item.deal_evaluation_id == current_evaluation_id
        assert not item.can_confirm_previous_rating

        with pytest.raises(ValueError, match="stale"):
            repository.confirm_previous_rating("target", current_evaluation_id, previous_event_id)
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (1,)
    finally:
        connection.close()


def test_material_fact_comparison_ignores_only_market_identity() -> None:
    evidence = {
        "evaluation_evidence": {
          "schema_version": "1",
          "candidate": {
            "listing_id": "target", "snapshot_id": 5, "eligibility_status": "eligible",
            "source_scope": "private_verified", "city_key": "ekibastuz",
            "currency_code": "KZT", "asking_price_minor": 100_000, "hardware": {},
            "summary_parser_version": "p1", "summary_catalog_version": "c1",
            "summary_knowledge_version": "k1", "summary_evidence_quality": "detail",
            "summary_title_sha256": "title", "market_run_id": "run-1",
            "market_dependency_sha256": "market-1",
          },
          "condition": {"analyzer_version": "a1", "source_sha256": "condition"},
          "seller": {}, "market_estimate": None,
        }
    }
    current = json.loads(json.dumps(evidence))
    current["evaluation_evidence"]["candidate"]["market_run_id"] = "run-2"
    current["evaluation_evidence"]["candidate"]["market_dependency_sha256"] = "market-2"
    assert same_material_listing_facts(json.dumps(evidence), json.dumps(current), "target")
    current["evaluation_evidence"]["candidate"]["snapshot_id"] = 6
    assert not same_material_listing_facts(json.dumps(evidence), json.dumps(current), "target")
    current = json.loads(json.dumps(evidence))
    current["evaluation_evidence"]["condition"]["source_sha256"] = "changed-condition"
    assert not same_material_listing_facts(json.dumps(evidence), json.dumps(current), "target")


def test_feedback_rejects_filtered_listing(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "app.sqlite3")
    SQLiteListingRepository(connection).record_observation(_observation("filtered"))
    connection.execute(
        "UPDATE advertisements SET eligibility_status = 'filtered_commercial' "
        "WHERE listing_id = 'filtered'"
    )
    connection.commit()

    with pytest.raises(ValueError, match="seller-eligible"):
        SQLiteRatingFeedbackRepository(connection).record(
            "filtered", 1, ListingLabel.BAD, LabelReason.SELLER
        )

    assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
    connection.close()


def _prepare(connection: sqlite3.Connection) -> int:
    _setup(connection)
    _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
    return int(
        connection.execute(
            "SELECT id FROM deal_evaluations WHERE listing_id = 'target'"
        ).fetchone()[0]
    )


def _append_test_evaluation(
    connection: sqlite3.Connection,
    band: str,
    *,
    provenance: str | None = None,
    eligible: int = 1,
) -> int:
    """Controlled projection fixture with evidence from the real evaluator."""
    if provenance is None:
        provenance = str(
            connection.execute(
                "SELECT provenance_json FROM deal_evaluations WHERE listing_id = 'target' LIMIT 1"
            ).fetchone()[0]
        )
    batch_id = connection.execute(
        """INSERT INTO deal_evaluation_batches (
            evaluated_at, evaluator_version, policy_schema_version, policy_sha256,
            hardware_catalog_schema_version, hardware_catalog_sha256, scope_json, input_sha256
        ) VALUES (?, 'test-projection', '1', 'p', '1', 'c', '{}', 'test')""",
        (NOW.isoformat(),),
    ).lastrowid
    evaluation_id = connection.execute(
        """INSERT INTO deal_evaluations (
            batch_id, listing_id, snapshot_id, market_run_id,
            eligible, band, asking_price_minor, liquidity, liquidity_source,
            condition_confidence, condition_risk, seller_risk, hard_reject_reasons_json,
            reserve_reasons_json, unknown_reasons_json, provenance_json
        ) VALUES (?, 'target',
                  (SELECT current_snapshot_id FROM advertisements WHERE listing_id = 'target'),
                  (SELECT last_run_id FROM market_summaries WHERE listing_id = 'target'),
                  ?, ?, 100000, 'unknown', 'unknown', 'low', 'unknown', 'unknown',
                  '[]', '[]', '[]', ?)""",
        (batch_id, eligible, band if eligible else None, provenance),
    ).lastrowid
    connection.commit()
    assert evaluation_id is not None
    return evaluation_id


def test_current_displayed_binding_and_relabels(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "exact.sqlite3")
    try:
        evaluation_id = _prepare(connection)
        repository = SQLiteRatingFeedbackRepository(connection)
        displayed = next(
            item for item in repository.list_candidates() if item.listing_id == "target"
        )
        assert displayed.system_band == "potential" and displayed.label is None
        assert displayed.asking_price_minor == 100_000
        assert displayed.evaluated_at == NOW.isoformat(timespec="seconds")
        assert displayed.can_label
        for label in (ListingLabel.HOT, ListingLabel.POTENTIAL):
            repository.record(
                "target", evaluation_id, label, LabelReason.PRICE, "  Owner  ", labelled_at=NOW
            )
        assert connection.execute(
            "SELECT label, deal_evaluation_id, notes FROM listing_label_events ORDER BY id"
        ).fetchall() == [("hot", evaluation_id, "Owner"), ("potential", evaluation_id, "Owner")]
        latest = next(item for item in repository.list_candidates() if item.listing_id == "target")
        assert latest.label == ListingLabel.POTENTIAL
        assert latest.human_deal_evaluation_id == evaluation_id and not latest.legacy_label
        assert latest.deal_evaluation_id == evaluation_id
        progress = repository.progress()
        assert (
            progress.event_total,
            progress.labelled_total,
            progress.bound_listing_total,
            progress.legacy_event_total,
        ) == (2, 1, 1, 0)
    finally:
        connection.close()


@pytest.mark.parametrize(
    "change",
    [
        "snapshot", "price", "currency", "city", "hardware", "parser", "catalog",
        "summary_identity",
        "knowledge", "quality", "condition", "missing_summary", "source_scope",
    ],
)
def test_changed_source_disables_row_and_rejects_stale_click(
    tmp_path: Path, change: str
) -> None:
    database_path = tmp_path / "stale.sqlite3"
    connection = initialize_database(database_path)
    try:
        evaluation_id = _prepare(connection)
        repository = SQLiteRatingFeedbackRepository(connection)
        displayed = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert displayed.can_label and displayed.deal_evaluation_id == evaluation_id
        # A different SQLite connection models the worker changing state after UI load.
        writer = initialize_database(database_path)
        try:
            if change == "snapshot":
                snapshot_id = writer.execute(
                    """INSERT INTO listing_snapshots (
                        listing_id, observed_at, content_hash, title, photo_urls_json
                    ) VALUES ('target', ?, 'new-snapshot', 'New title', '[]')""",
                    (NOW.isoformat(),),
                ).lastrowid
                writer.execute(
                    "UPDATE advertisements SET current_snapshot_id = ? WHERE listing_id = 'target'",
                    (snapshot_id,),
                )
            elif change == "condition":
                snapshot_id = int(writer.execute(
                    "SELECT MAX(id) FROM listing_snapshots WHERE listing_id = 'target'"
                ).fetchone()[0])
                _condition_analysis(writer, snapshot_id, "полностью исправен")
            elif change == "missing_summary":
                writer.execute("DELETE FROM market_summaries WHERE listing_id = 'target'")
            else:
                assignment = {
                    "price": "asking_price_minor = 90000",
                    "currency": "currency_code = 'USD'",
                    "city": "city_key = 'алматы'",
                    "hardware": "ram_gb = 32",
                    "parser": "parser_version = 'parser-2'",
                    "catalog": "catalog_version = 'catalog-2'",
                    "knowledge": "knowledge_version = 'knowledge-2'",
                    "quality": "evidence_quality = 'partial_summary'",
                    "summary_identity": "title_sha256 = 'new-title-hash'",
                    "source_scope": "source_scope = 'legacy_unverified'",
                }[change]
                writer.execute(
                    f"UPDATE market_summaries SET {assignment} WHERE listing_id = 'target'"
                )
            writer.commit()
        finally:
            writer.close()
        current = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert current.deal_evaluation_id == evaluation_id and not current.can_label
        with pytest.raises(ValueError, match="stale"):
            repository.record("target", evaluation_id, ListingLabel.HOT, LabelReason.PRICE)
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
        assert not connection.in_transaction
    finally:
        connection.close()


@pytest.mark.parametrize("newer_batch", ["same_source", "changed_source", "ineligible"])
def test_new_batch_rejects_displayed_evaluation_without_substitution(
    tmp_path: Path, newer_batch: str
) -> None:
    connection = initialize_database(tmp_path / "batch.sqlite3")
    try:
        evaluation_id = _prepare(connection)
        repository = SQLiteRatingFeedbackRepository(connection)
        displayed = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert displayed.can_label
        if newer_batch == "changed_source":
            connection.execute("UPDATE market_summaries SET asking_price_minor = 90000")
            connection.commit()
            assert _service(connection).execute(
                enabled_cities=("Экибастуз",), as_of=NOW + timedelta(minutes=1)
            )
        else:
            _append_test_evaluation(connection, "bad", eligible=int(newer_batch != "ineligible"))
        with pytest.raises(ValueError, match="stale"):
            repository.record("target", evaluation_id, ListingLabel.HOT, LabelReason.PRICE)
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
        assert not connection.in_transaction
        current = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert current.can_label == (newer_batch in {"same_source", "changed_source"})
    finally:
        connection.close()


def test_new_collection_run_id_alone_keeps_the_current_evaluation_labelable(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "new-run-same-source.sqlite3")
    try:
        evaluation_id = _prepare(connection)
        connection.execute("UPDATE market_summaries SET last_run_id = 'different-run'")
        connection.commit()

        repository = SQLiteRatingFeedbackRepository(connection)
        item = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert item.can_label and item.deal_evaluation_id == evaluation_id
        repository.record("target", evaluation_id, ListingLabel.HOT, LabelReason.PRICE)
        assert connection.execute(
            "SELECT deal_evaluation_id FROM listing_label_events"
        ).fetchone() == (evaluation_id,)
    finally:
        connection.close()


@pytest.mark.parametrize("other_city_has_candidate", [False, True])
def test_unrelated_city_batch_preserves_binding_after_restart(
    tmp_path: Path, other_city_has_candidate: bool,
) -> None:
    database_path = tmp_path / "unrelated-city.sqlite3"
    connection = initialize_database(database_path)
    try:
        displayed_id = _prepare(connection)
        if other_city_has_candidate:
            _insert(connection, "other-city", price=90000, city="almaty", detail=True)
        assert _service(connection).execute(enabled_cities=("Алматы",), as_of=NOW)
        latest_batch_id = connection.execute(
            "SELECT MAX(id) FROM deal_evaluation_batches"
        ).fetchone()[0]
        assert connection.execute(
            "SELECT COUNT(*) FROM deal_evaluations WHERE batch_id = ?", (latest_batch_id,)
        ).fetchone() == (int(other_city_has_candidate),)
        current = next(
            item for item in SQLiteRatingFeedbackRepository(connection).list_candidates()
            if item.listing_id == "target"
        )
        assert current.can_label and current.deal_evaluation_id == displayed_id
    finally:
        connection.close()
    restarted = initialize_database(database_path)
    try:
        repository = SQLiteRatingFeedbackRepository(restarted)
        current = next(item for item in repository.list_candidates() if item.listing_id == "target")
        assert current.can_label and current.deal_evaluation_id == displayed_id
        for label in (ListingLabel.HOT, ListingLabel.POTENTIAL):
            repository.record("target", displayed_id, label, LabelReason.PRICE)
        assert restarted.execute(
            "SELECT label, deal_evaluation_id FROM listing_label_events ORDER BY id"
        ).fetchall() == [("hot", displayed_id), ("potential", displayed_id)]
    finally:
        restarted.close()


@pytest.mark.parametrize("failure", ["persistence", "candidate"])
def test_failed_evaluation_preserves_current_binding(tmp_path: Path, failure: str) -> None:
    connection = initialize_database(tmp_path / "failed-refresh.sqlite3")
    try:
        displayed_id = _prepare(connection)
        batch_count = connection.execute("SELECT COUNT(*) FROM deal_evaluation_batches").fetchone()
        if failure == "persistence":
            with patch.object(
                SQLiteDealEvaluationRepository, "append_batch",
                side_effect=PersistenceError("failed"),
            ), pytest.raises(PersistenceError, match="failed"):
                _service(connection).execute(enabled_cities=("Алматы",), as_of=NOW)
            assert connection.execute(
                "SELECT COUNT(*) FROM deal_evaluation_batches"
            ).fetchone() == batch_count
        else:
            # A skipped candidate may leave a durable empty same-city batch; it does
            # not itself prove that this listing's prior evaluation was superseded.
            with patch(
                "ai_laptop_hunter.application.deal_evaluation_refresh.evaluate_deal_batch",
                side_effect=[ValueError("input failed"), ()],
            ):
                assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
            assert connection.execute(
                "SELECT COUNT(*) FROM deal_evaluations WHERE batch_id = "
                "(SELECT MAX(id) FROM deal_evaluation_batches)"
            ).fetchone() == (0,)
        repository = SQLiteRatingFeedbackRepository(connection)
        current = next(item for item in repository.list_candidates() if item.listing_id == "target")
        assert current.can_label and current.deal_evaluation_id == displayed_id
        repository.record("target", displayed_id, ListingLabel.HOT, LabelReason.PRICE)
    finally:
        connection.close()


def test_relevant_comparable_reevaluation_supersedes_exact_displayed_binding(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "market-reevaluation.sqlite3")
    try:
        displayed_id = _prepare(connection)
        connection.execute(
            "UPDATE market_summaries SET asking_price_minor = asking_price_minor + 50000 "
            "WHERE listing_id LIKE 'comparable-%'"
        )
        connection.commit()
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        repository = SQLiteRatingFeedbackRepository(connection)
        with pytest.raises(ValueError, match="stale"):
            repository.record("target", displayed_id, ListingLabel.HOT, LabelReason.PRICE)
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
        current = next(item for item in repository.list_candidates() if item.listing_id == "target")
        assert current.can_label and current.deal_evaluation_id != displayed_id
        assert current.deal_evaluation_id is not None
        repository.record("target", current.deal_evaluation_id, ListingLabel.HOT, LabelReason.PRICE)
    finally:
        connection.close()


@pytest.mark.parametrize(
    "assignment",
    ["seller_type = 'commercial'", "commercial_score = 99", "commercial_confidence = 0.5"],
)
def test_seller_heuristic_change_on_private_snapshot_keeps_labelable(
    tmp_path: Path, assignment: str
) -> None:
    connection = initialize_database(tmp_path / "seller.sqlite3")
    try:
        _setup(connection)
        seller_id = _link_seller(connection, "target")
        connection.execute(
            "UPDATE sellers SET seller_type = 'private', commercial_score = 15, "
            "commercial_confidence = 0.95 WHERE internal_id = ?", (seller_id,)
        )
        connection.commit()
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        repository = SQLiteRatingFeedbackRepository(connection)
        displayed = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert displayed.can_label and displayed.deal_evaluation_id is not None
        connection.execute(f"UPDATE sellers SET {assignment} WHERE internal_id = ?", (seller_id,))
        connection.commit()
        current = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert current.can_label
        repository.record(
            "target", displayed.deal_evaluation_id, ListingLabel.BAD, LabelReason.SELLER
        )
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (1,)
    finally:
        connection.close()


def test_condition_payload_identity_not_timestamp_controls_freshness(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "condition.sqlite3")
    try:
        _setup(connection)
        snapshot_id = int(connection.execute(
            "SELECT MAX(id) FROM listing_snapshots WHERE listing_id = 'target'"
        ).fetchone()[0])
        _condition_analysis(connection, snapshot_id, "полностью исправен")
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        repository = SQLiteRatingFeedbackRepository(connection)
        displayed = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert displayed.can_label and displayed.deal_evaluation_id is not None
        # A later analysis with the same payload/version/time is still valid.
        connection.execute(
            """INSERT INTO analysis_runs (
                listing_id, snapshot_id, analyzer_version, rating_version, completed_at,
                confidence, rating, explanation_json, extracted_attributes_json
            ) SELECT listing_id, snapshot_id, analyzer_version, 'new-rating-version', completed_at,
                     confidence, rating, explanation_json, extracted_attributes_json
              FROM analysis_runs WHERE snapshot_id = ? ORDER BY id DESC LIMIT 1""",
            (snapshot_id,),
        )
        connection.commit()
        assert next(i for i in repository.list_candidates() if i.listing_id == "target").can_label
        repository.record(
            "target", displayed.deal_evaluation_id, ListingLabel.HOT, LabelReason.OTHER
        )
        # Same snapshot, same analyzer and timestamp, but different durable source payload.
        connection.execute(
            """INSERT INTO analysis_runs (
                listing_id, snapshot_id, analyzer_version, rating_version, completed_at,
                confidence, rating, explanation_json, extracted_attributes_json
            ) SELECT listing_id, snapshot_id, analyzer_version, 'changed-rating-version',
                     completed_at, confidence, rating, explanation_json, '{}'
              FROM analysis_runs WHERE snapshot_id = ? ORDER BY id DESC LIMIT 1""",
            (snapshot_id,),
        )
        connection.commit()
        current = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert not current.can_label
        with pytest.raises(ValueError, match="stale"):
            repository.record(
                "target", displayed.deal_evaluation_id, ListingLabel.BAD, LabelReason.OTHER
            )
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (1,)
    finally:
        connection.close()


@pytest.mark.parametrize("has_analysis", [False, True])
def test_checkpoint_condition_without_hash_requires_provable_absence_or_refresh(
    tmp_path: Path, has_analysis: bool
) -> None:
    connection = initialize_database(tmp_path / "checkpoint.sqlite3")
    try:
        _setup(connection)
        if has_analysis:
            snapshot_id = int(connection.execute(
                "SELECT MAX(id) FROM listing_snapshots WHERE listing_id = 'target'"
            ).fetchone()[0])
            _condition_analysis(connection, snapshot_id, "полностью исправен")
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        original = str(connection.execute(
            "SELECT provenance_json FROM deal_evaluations WHERE listing_id = 'target'"
        ).fetchone()[0])
        payload = json.loads(original)
        del payload["evaluation_evidence"]["condition"]["source_sha256"]
        checkpoint_id = _append_test_evaluation(
            connection, "potential", provenance=json.dumps(payload)
        )
        repository = SQLiteRatingFeedbackRepository(connection)
        current = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert current.can_label is not has_analysis
        if has_analysis:
            with pytest.raises(ValueError, match="stale"):
                repository.record("target", checkpoint_id, ListingLabel.HOT, LabelReason.OTHER)
            assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (
                0,
            )
        else:
            repository.record("target", checkpoint_id, ListingLabel.HOT, LabelReason.OTHER)
        # Normal refresh upgrades the evidence without mutating any frozen checkpoint row.
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        refreshed = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert refreshed.can_label and refreshed.deal_evaluation_id != checkpoint_id
        assert connection.execute(
            "SELECT provenance_json FROM deal_evaluations WHERE id = ?", (checkpoint_id,)
        ).fetchone() == (json.dumps(payload),)
    finally:
        connection.close()


@pytest.mark.parametrize("changed_field", ["title", "description", "price_minor"])
def test_detail_reversion_to_older_snapshot_rejects_displayed_evaluation(
    tmp_path: Path, changed_field: str
) -> None:
    connection = initialize_database(tmp_path / "reversion.sqlite3")
    try:
        _setup(connection)
        listings = SQLiteListingRepository(connection)
        original = _observation("target")
        first = listings.record_observation(original)
        changed = replace(
            original,
            title="Changed title" if changed_field == "title" else original.title,
            description=(
                "слабая батарея" if changed_field == "description" else original.description
            ),
            price_minor=90000 if changed_field == "price_minor" else original.price_minor,
            observed_at=NOW,
        )
        second = listings.record_observation(changed)
        assert second.snapshot_id > first.snapshot_id
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        repository = SQLiteRatingFeedbackRepository(connection)
        displayed = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert displayed.can_label and displayed.deal_evaluation_id is not None
        reverted = listings.record_observation(
            replace(original, observed_at=NOW + timedelta(minutes=1))
        )
        assert reverted.snapshot_id == first.snapshot_id and not reverted.created_snapshot
        assert connection.execute(
            "SELECT MAX(id) FROM listing_snapshots WHERE listing_id = 'target'"
        ).fetchone() == (second.snapshot_id,)
        current = next(i for i in repository.list_candidates() if i.listing_id == "target")
        assert not current.can_label
        with pytest.raises(ValueError, match="stale"):
            repository.record(
                "target", displayed.deal_evaluation_id, ListingLabel.BAD, LabelReason.CONDITION
            )
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
    finally:
        connection.close()


@pytest.mark.parametrize("band", list(ListingLabel))
def test_all_bands_and_human_labels_without_system_side_effects(
    tmp_path: Path, band: ListingLabel
) -> None:
    connection = initialize_database(tmp_path / "bands.sqlite3")
    try:
        _prepare(connection)
        evaluation_id = _append_test_evaluation(connection, band.value)
        SQLiteDealEvaluationRepository(connection).reconcile_hot_notifications(NOW)
        tables = (
            "advertisements",
            "market_summaries",
            "deal_evaluations",
            "notifications",
            "deal_evaluation_batches",
            "analysis_jobs",
            "sellers",
        )
        before = {
            table: connection.execute(f"SELECT * FROM {table}").fetchall() for table in tables
        }
        repository = SQLiteRatingFeedbackRepository(connection)
        item = next(item for item in repository.list_candidates() if item.listing_id == "target")
        assert item.system_band == band.value and item.can_label and item.label is None
        repository.record("target", evaluation_id, ListingLabel.BAD, LabelReason.OTHER)
        repository.record("target", evaluation_id, band, LabelReason.OTHER)
        assert {
            table: connection.execute(f"SELECT * FROM {table}").fetchall() for table in tables
        } == before
        assert connection.execute(
            "SELECT label FROM listing_label_events ORDER BY id DESC LIMIT 1"
        ).fetchone() == (band.value,)
    finally:
        connection.close()


@pytest.mark.parametrize(
    "failure",
    ["wrong_listing", "missing", "ineligible", "removed", "legacy", "unsupported", "invalid_json"],
)
def test_invalid_binding_is_rejected(tmp_path: Path, failure: str) -> None:
    connection = initialize_database(tmp_path / "rejected.sqlite3")
    try:
        evaluation_id = _prepare(connection)
        listing_id = "target"
        if failure == "wrong_listing":
            listing_id = "comparable-0"
        elif failure == "missing":
            evaluation_id = 9999
        elif failure == "removed":
            connection.execute("UPDATE advertisements SET status = 'removed'")
            connection.commit()
        elif failure == "ineligible":
            evaluation_id = _append_test_evaluation(connection, "bad", eligible=0)
        else:
            payload = {
                "legacy": "{}",
                "unsupported": '{"evaluation_evidence":{"schema_version":"2"}}',
                "invalid_json": "invalid",
            }[failure]
            evaluation_id = _append_test_evaluation(connection, "ordinary", provenance=payload)
            item = next(
                item
                for item in SQLiteRatingFeedbackRepository(connection).list_candidates()
                if item.listing_id == "target"
            )
            assert not item.can_label
        with pytest.raises(ValueError):
            SQLiteRatingFeedbackRepository(connection).record(
                listing_id, evaluation_id, ListingLabel.HOT, LabelReason.PRICE
            )
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
        assert not connection.in_transaction
    finally:
        connection.close()


def test_validation_and_counts_keep_filtered_history(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "validation.sqlite3")
    try:
        evaluation_id = _prepare(connection)
        repository = SQLiteRatingFeedbackRepository(connection)
        with pytest.raises(ValueError, match="1000"):
            repository.record(
                "target", evaluation_id, ListingLabel.HOT, LabelReason.PRICE, "x" * 1001
            )
        with pytest.raises(ValueError, match="explicit human"):
            repository.record("target", evaluation_id, ListingLabel.HOT, "fake")  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="timezone"):
            repository.record(
                "target",
                evaluation_id,
                ListingLabel.HOT,
                LabelReason.PRICE,
                labelled_at=datetime(2026, 9, 1),
            )
        repository.record("target", evaluation_id, ListingLabel.HOT, LabelReason.PRICE)
        repository.record("target", evaluation_id, ListingLabel.BAD, LabelReason.CONDITION)
        connection.execute("UPDATE advertisements SET eligibility_status = 'filtered_blacklist'")
        connection.commit()
        progress = repository.progress()
        assert (progress.event_total, progress.labelled_total, progress.bound_listing_total) == (
            2,
            1,
            1,
        )
        assert progress.bad == 1 and progress.hot == 0
        assert repository.list_candidates() == []
    finally:
        connection.close()


def test_feedback_does_not_rollback_an_unrelated_open_transaction(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "pending.sqlite3")
    try:
        evaluation_id = _prepare(connection)
        connection.execute("UPDATE advertisements SET title = 'Pending owner update'")
        with pytest.raises(PersistenceError, match="idle SQLite connection"):
            SQLiteRatingFeedbackRepository(connection).record(
                "target", evaluation_id, ListingLabel.HOT, LabelReason.PRICE
            )
        assert connection.in_transaction
        assert connection.execute(
            "SELECT title FROM advertisements WHERE listing_id = 'target'"
        ).fetchone() == ("Pending owner update",)
        connection.rollback()
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
    finally:
        connection.close()


def test_qt_click_exact_binding_and_failure_no_false_success(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ai_laptop_hunter.presentation.rating_feedback_panel import RatingFeedbackPanel
    from ai_laptop_hunter.presentation.theme import apply_application_theme

    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    apply_application_theme(app, Path(__file__).parents[1] / "resources/fonts/Inter-Variable.ttf")
    connection = initialize_database(tmp_path / "qt.sqlite3")
    displayed_id = _prepare(connection)
    panel = RatingFeedbackPanel(SQLiteRatingFeedbackRepository(connection))

    def cell_text(column: int) -> str:
        cell = panel._table.item(panel._table.currentRow(), column)
        assert cell is not None
        return cell.text()

    try:
        panel.resize(1400, 600)
        panel.show()
        row = next(i for i, item in enumerate(panel._items) if item.listing_id == "target")
        panel._table.selectRow(row)
        app.processEvents()
        assert cell_text(2) == "Экибастуз"
        assert cell_text(3) == "Перспективное"
        assert cell_text(4) == "Без оценки"
        assert all(button.isEnabled() for button in panel._label_buttons)
        price_header = panel._table.horizontalHeaderItem(1)
        assert price_header is not None and price_header.text() == "Цена объявления"
        assert "Ваши оценки: Выгодное: 0" in panel._progress_text.text()
        system_header = panel._table.horizontalHeaderItem(3)
        assert system_header is not None and system_header.text() == "Оценка системы"
        assert panel._table.columnWidth(0) >= 300
        assert panel._table.columnWidth(3) >= 100
        assert panel._table.columnWidth(5) >= 100
        _append_test_evaluation(connection, "bad")
        with patch(
            "ai_laptop_hunter.presentation.rating_feedback_panel.QMessageBox.warning"
        ) as warn:
            panel._label_buttons[0].click()
            warn.assert_called_once()
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
        # A stale click refreshes automatically; no manual refresh is necessary.
        refreshed = panel._selected()
        assert refreshed is not None and refreshed.can_label
        refreshed_id = refreshed.deal_evaluation_id
        assert refreshed_id != displayed_id
        panel._label_buttons[0].click()
        app.processEvents()
        assert connection.execute(
            "SELECT label, deal_evaluation_id FROM listing_label_events"
        ).fetchall() == [("hot", refreshed_id)]
        assert cell_text(3) == "Невыгодное"
        assert cell_text(4) == "Выгодное"
        assert "Ваши оценки: Выгодное: 1" in panel._progress_text.text()
        connection.execute("""CREATE TRIGGER reject_test_label BEFORE INSERT ON listing_label_events
                             BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        connection.commit()
        with patch(
            "ai_laptop_hunter.presentation.rating_feedback_panel.QMessageBox.warning"
        ) as warn:
            panel._label_buttons[1].click()
            warn.assert_called_once()
        assert cell_text(4) == "Выгодное"
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (1,)
        assert not connection.in_transaction
        assert panel.grab().save(str(tmp_path / "stage7a-feedback.png"))
    finally:
        panel.close()
        connection.close()


def test_qt_empty_feedback_has_explicit_human_summary_and_disabled_actions(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ai_laptop_hunter.presentation.rating_feedback_panel import RatingFeedbackPanel

    app = QApplication.instance() or QApplication([])
    connection = initialize_database(tmp_path / "empty-feedback.sqlite3")
    panel = RatingFeedbackPanel(SQLiteRatingFeedbackRepository(connection))
    try:
        panel.resize(1400, 600)
        panel.show()
        app.processEvents()
        assert panel._table.rowCount() == 0
        assert "Ваши оценки: Выгодное: 0" in panel._progress_text.text()
        assert "С данными нового формата: 0" in panel._progress_text.text()
        assert "Оценено объявлений:" in panel._progress.format()
        assert all(not button.isEnabled() for button in panel._label_buttons)
        assert not panel._open.isEnabled()
        assert panel._table.columnWidth(0) >= 300
        panel._table.setColumnWidth(5, 220)
        panel.refresh()
        assert panel._table.columnWidth(5) == 220
        panel.resize(900, 600)
        app.processEvents()
        assert panel._table.horizontalScrollBar().maximum() > 0
    finally:
        panel.close()
        connection.close()


def test_qt_unbindable_rows_disable_actions(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from ai_laptop_hunter.presentation.rating_feedback_panel import RatingFeedbackPanel

    app = QApplication.instance() or QApplication([])
    connection = initialize_database(tmp_path / "disabled.sqlite3")
    _prepare(connection)
    _insert(connection, "no-evaluation", price=80000, detail=True)
    _append_test_evaluation(connection, "ordinary", provenance=json.dumps({}))
    panel = RatingFeedbackPanel(SQLiteRatingFeedbackRepository(connection))
    try:
        for listing_id in ("target", "no-evaluation"):
            row = next(i for i, item in enumerate(panel._items) if item.listing_id == listing_id)
            panel._table.selectRow(row)
            app.processEvents()
            assert all(not button.isEnabled() for button in panel._label_buttons)
            assert "Оценка обновляется" in panel._binding_text.text()
        panel._save(ListingLabel.HOT)
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
    finally:
        panel.close()
        connection.close()


def test_qt_previous_rating_confirmation_is_explicit_and_shows_prior_decision(
    tmp_path: Path,
) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox

    from ai_laptop_hunter.presentation.rating_feedback_panel import RatingFeedbackPanel

    app = QApplication.instance() or QApplication([])
    connection = initialize_database(tmp_path / "qt-confirm-previous.sqlite3")
    try:
        previous_evaluation_id = _prepare(connection)
        repository = SQLiteRatingFeedbackRepository(connection)
        repository.record(
            "target", previous_evaluation_id, ListingLabel.POTENTIAL,
            LabelReason.HARDWARE, "Проверить состояние", labelled_at=NOW,
        )
        previous_event_id = int(
            connection.execute("SELECT MAX(id) FROM listing_label_events").fetchone()[0]
        )
        current_evaluation_id = _append_test_evaluation(connection, "bad")
        panel = RatingFeedbackPanel(repository)
        panel.resize(1400, 600)
        panel.show()
        target_row = next(
            index for index, item in enumerate(panel._items) if item.listing_id == "target"
        )
        panel._table.selectRow(target_row)
        app.processEvents()
        assert panel._confirm_previous.isEnabled()

        with patch(
            "ai_laptop_hunter.presentation.rating_feedback_panel.QMessageBox.question",
            return_value=QMessageBox.StandardButton.No,
        ) as question:
            panel._confirm_previous.click()
            assert "Перспективное" in question.call_args.args[2]
            assert "Характеристики" in question.call_args.args[2]
            assert "Проверить состояние" in question.call_args.args[2]
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (1,)

        with patch(
            "ai_laptop_hunter.presentation.rating_feedback_panel.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            panel._confirm_previous.click()
        app.processEvents()
        assert connection.execute(
            "SELECT label, reason_code, notes, deal_evaluation_id "
            "FROM listing_label_events WHERE id = ?",
            (previous_event_id + 1,),
        ).fetchone() == (
            "potential", "hardware", "Проверить состояние", current_evaluation_id
        )
        assert not panel._confirm_previous.isEnabled()
    finally:
        if "panel" in locals():
            panel.close()
        connection.close()


def _observation(listing_id: str) -> ListingObservation:
    return ListingObservation(
        listing_id=listing_id,
        source_url=f"https://www.olx.kz/d/obyavlenie/example-ID{listing_id}.html",
        title=f"Laptop {listing_id}",
        description="Verified source text",
        price_minor=100_000,
        currency_code="KZT",
        location_text="Алматы",
        published_at_text="Сегодня",
        photo_urls=("https://example.invalid/photo.jpg",),
        observed_at=datetime(2026, 9, 1, tzinfo=UTC),
    )


def test_progress_counts_only_rows_that_can_really_be_labelled(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "progress-current.sqlite3")
    try:
        _prepare(connection)
        # Pending evidence in another city does not change target's comparable pool.
        _insert(connection, "pending", price=80000, detail=True, city="astana")
        repository = SQLiteRatingFeedbackRepository(connection)
        items = repository.list_candidates()
        progress = repository.progress(items)
        assert progress.labelable_total == sum(item.can_label for item in items) == 1
        assert progress.updating_total == len(items) - 1
        # An unrelated empty city batch must preserve the exact current evaluation.
        assert _service(connection).execute(enabled_cities=("Алматы",), as_of=NOW)
        items = repository.list_candidates()
        progress = repository.progress(items)
        assert any(item.system_band is not None for item in items)
        assert progress.labelable_total == 1
        assert progress.updating_total == len(items) - 1
    finally:
        connection.close()


def test_verified_private_automatic_filter_is_not_a_rating_gate(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "commercial-history.sqlite3")
    try:
        evaluation_id = _prepare(connection)
        connection.execute(
            "UPDATE advertisements SET eligibility_status = 'filtered_commercial' "
            "WHERE listing_id = 'target'"
        )
        connection.commit()
        repository = SQLiteRatingFeedbackRepository(connection)
        item = next(item for item in repository.list_candidates() if item.listing_id == "target")
        assert item.can_label and item.deal_evaluation_id == evaluation_id
        repository.record("target", evaluation_id, ListingLabel.HOT, LabelReason.PRICE)
        assert repository.progress().bound_listing_total == 1
    finally:
        connection.close()


def test_private_rating_preserves_explicit_blacklist_and_whitelist_precedence(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "explicit-decision.sqlite3")
    try:
        _setup(connection)
        seller_id = _link_seller(connection, "target")
        _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        repository = SQLiteRatingFeedbackRepository(connection)
        displayed = next(
            item for item in repository.list_candidates() if item.listing_id == "target"
        )
        assert displayed.can_label and displayed.deal_evaluation_id is not None
        connection.execute(
            "UPDATE sellers SET blacklist_status = 1 WHERE internal_id = ?", (seller_id,)
        )
        connection.commit()
        assert "target" not in {item.listing_id for item in repository.list_candidates()}
        with pytest.raises(ValueError, match="seller-eligible"):
            repository.record(
                "target", displayed.deal_evaluation_id, ListingLabel.BAD, LabelReason.SELLER
            )
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (0,)
        connection.execute(
            "UPDATE sellers SET whitelist_status = 1 WHERE internal_id = ?", (seller_id,)
        )
        connection.commit()
        item = next(item for item in repository.list_candidates() if item.listing_id == "target")
        assert item.can_label
        repository.record(
            "target", displayed.deal_evaluation_id, ListingLabel.HOT, LabelReason.PRICE
        )
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone() == (1,)
    finally:
        connection.close()


def test_qt_completion_refreshes_visible_panel_and_next_hidden_activation(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from threading import Thread

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from ai_laptop_hunter.presentation.main import _EvaluationRefreshBridge
    from ai_laptop_hunter.presentation.rating_feedback_panel import RatingFeedbackPanel

    app = QApplication.instance() or QApplication([])
    connection = initialize_database(tmp_path / "qt-auto-refresh.sqlite3")
    _prepare(connection)
    panel = RatingFeedbackPanel(SQLiteRatingFeedbackRepository(connection))
    bridge = _EvaluationRefreshBridge()
    bridge.refreshed.connect(panel.evaluations_refreshed, Qt.ConnectionType.QueuedConnection)
    try:
        panel.show()
        app.processEvents()
        row = next(i for i, item in enumerate(panel._items) if item.listing_id == "target")
        panel._table.selectRow(row)
        # Mutated market input makes the currently displayed source stale.
        connection.execute(
            "UPDATE market_summaries SET asking_price_minor = 90000 WHERE listing_id='target'"
        )
        connection.commit()
        panel.refresh()
        assert all(not button.isEnabled() for button in panel._label_buttons)
        assert "Оценка обновляется" in panel._binding_text.text()
        assert "Можно оценить: 0" in panel._progress_text.text()
        panel.resize(1400, 640)
        app.processEvents()
        assert panel.grab().save(str(tmp_path / "ratings-pending.png"))
        assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
        worker = Thread(target=bridge.refreshed.emit)
        worker.start()
        worker.join()
        # Worker emission is queued: QWidget access has not happened on worker.
        assert all(not button.isEnabled() for button in panel._label_buttons)
        app.processEvents()
        assert all(button.isEnabled() for button in panel._label_buttons)
        selected = panel._selected()
        assert selected is not None and selected.asking_price_minor == 90000
        assert panel.grab().save(str(tmp_path / "ratings-current.png"))
        panel.hide()
        displayed_id = selected.deal_evaluation_id
        newer_id = _append_test_evaluation(connection, "bad")
        worker = Thread(target=bridge.refreshed.emit)
        worker.start()
        worker.join()
        app.processEvents()
        assert bool(panel._refresh_pending)
        selected = panel._selected()
        assert selected is not None and selected.deal_evaluation_id == displayed_id
        panel.show()
        app.processEvents()
        assert not bool(panel._refresh_pending)
        selected = panel._selected()
        assert selected is not None and selected.deal_evaluation_id == newer_id
        assert all(button.isEnabled() for button in panel._label_buttons)
        # Completion of another city's empty batch must not turn a selected current
        # evaluation back into a permanently disabled "updating" row.
        assert _service(connection).execute(enabled_cities=("Алматы",), as_of=NOW)
        worker = Thread(target=bridge.refreshed.emit)
        worker.start()
        worker.join()
        app.processEvents()
        selected = panel._selected()
        assert selected is not None and selected.deal_evaluation_id == newer_id
        assert all(button.isEnabled() for button in panel._label_buttons)
        assert "Можно оценить: 1" in panel._progress_text.text()
    finally:
        panel.close()
        connection.close()

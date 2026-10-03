"""Synthetic Stage 8A persistence, observer isolation and real worker integration."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from test_deal_evaluation_persistence import (
    NOW,
    ROOT,
    _condition_analysis,
    _insert,
    _service,
    _setup,
)
from test_personalization_artifacts import _result

from ai_laptop_hunter.application import deal_evaluation_runtime as runtime_module
from ai_laptop_hunter.application.deal_evaluation_runtime import DealEvaluationRuntime
from ai_laptop_hunter.application.personalization_artifact import PersonalizationArtifact
from ai_laptop_hunter.application.personalization_dataset import BuildPersonalizationDataset
from ai_laptop_hunter.application.personalization_features import extract_personalization_features
from ai_laptop_hunter.application.personalization_model import PersonalizationCandidate
from ai_laptop_hunter.application.shadow_personalization import (
    ObserveShadowPersonalization,
    ShadowObservationResult,
)
from ai_laptop_hunter.domain.personalization import ListingLabel
from ai_laptop_hunter.infrastructure.migrations.runner import apply_migrations
from ai_laptop_hunter.infrastructure.personalization_artifacts import PersonalizationArtifactStore
from ai_laptop_hunter.infrastructure.repositories.personalization import (
    SQLitePersonalizationRepository,
)
from ai_laptop_hunter.infrastructure.repositories.shadow_predictions import (
    SQLiteShadowPredictionRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database


@pytest.fixture
def database(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = initialize_database(tmp_path / "application.sqlite3")
    _setup(connection)
    assert _service(connection).execute(enabled_cities=("Экибастуз",), as_of=NOW)
    _service(connection).reconcile_notifications(NOW)
    try:
        yield connection
    finally:
        connection.close()


def _selected(tmp_path: Path, fingerprint: str = "a") -> PersonalizationArtifact:
    store = PersonalizationArtifactStore(tmp_path)
    artifact = PersonalizationArtifact.from_training_result(
        replace(_result(), dataset_fingerprint=fingerprint * 64)
    )
    store.save(artifact)
    store.select(artifact.artifact_id)
    return artifact


def _observer(connection: sqlite3.Connection, tmp_path: Path) -> ObserveShadowPersonalization:
    return ObserveShadowPersonalization(
        PersonalizationArtifactStore(tmp_path),
        SQLiteShadowPredictionRepository(connection),
    )


def _snapshot(connection: sqlite3.Connection) -> dict[str, list[Any]]:
    # Cover authority, order inputs, notifications, human events and collector inputs.
    tables = (
        "deal_evaluations",
        "deal_evaluation_batches",
        "notifications",
        "listing_label_events",
        "advertisements",
        "listing_snapshots",
        "sellers",
        "market_summaries",
    )
    return {table: connection.execute(f"SELECT * FROM {table}").fetchall() for table in tables}


def test_no_selection_does_not_autoselect_saved_newest(
    database: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    store = PersonalizationArtifactStore(tmp_path)
    store.save(PersonalizationArtifact.from_training_result(_result()))
    before = _snapshot(database)
    assert _observer(database, tmp_path).execute(as_of=NOW) == ShadowObservationResult()
    assert database.execute(
        "SELECT COUNT(*) FROM personalization_shadow_predictions"
    ).fetchone() == (0,)
    assert _snapshot(database) == before


def test_exact_roundtrip_idempotency_new_artifact_history_and_restart(
    database: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    artifact = _selected(tmp_path)
    repository = SQLiteShadowPredictionRepository(database)
    (source,) = repository.pending_current(artifact.artifact_id)
    features = extract_personalization_features(
        source.evaluation,
        json.loads(source.provenance_json)["evaluation_evidence"],
    )
    before = _snapshot(database)
    order = _service(database)._evaluations.page_opportunities("hot")
    observer = _observer(database, tmp_path)
    assert observer.execute(as_of=NOW).stored == 1
    assert observer.execute(as_of=NOW + timedelta(seconds=1)).stored == 0
    (record,) = repository.for_evaluation(source.deal_evaluation_id)
    assert (record.deal_evaluation_id, record.listing_id, record.artifact_id) == (
        source.deal_evaluation_id,
        "target",
        artifact.artifact_id,
    )
    prediction = artifact.candidate.predict(features)
    assert (record.hot, record.potential, record.ordinary, record.bad) == prediction.probabilities
    assert record.predicted_class == prediction.predicted_class.value == "hot"
    assert record.artifact_schema_version == record.feature_schema_version == "1"
    assert record.predicted_at == NOW.isoformat(timespec="microseconds")
    other = _selected(tmp_path, "b")
    assert observer.execute(as_of=NOW + timedelta(seconds=2)).stored == 1
    assert [r.artifact_id for r in repository.for_evaluation(source.deal_evaluation_id)] == [
        artifact.artifact_id,
        other.artifact_id,
    ]
    assert _snapshot(database) == before
    assert _service(database)._evaluations.page_opportunities("hot") == order
    restarted = initialize_database(tmp_path / "application.sqlite3")
    try:
        assert _observer(restarted, tmp_path).execute(as_of=NOW).stored == 0
        assert (
            SQLiteShadowPredictionRepository(restarted).for_evaluation(source.deal_evaluation_id)[0]
            == record
        )
        assert restarted.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert restarted.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        restarted.close()


@pytest.mark.parametrize(
    "failure", ["missing", "corrupt", "incompatible", "selection", "predict", "storage"]
)
def test_failure_is_observable_and_preserves_all_deterministic_state(
    database: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    artifact = _selected(tmp_path)
    path = tmp_path / "personalization/artifacts" / f"{artifact.artifact_id}.json"
    if failure == "missing":
        path.unlink()
    elif failure == "corrupt":
        path.write_bytes(b"{bad")
    elif failure == "incompatible":
        value = json.loads(path.read_bytes())
        value["content"]["feature_schema_version"] = "999"
        path.write_text(json.dumps(value), encoding="utf-8")
    elif failure == "selection":
        (tmp_path / "personalization/selection.json").write_bytes(b"{bad")
    elif failure == "predict":
        monkeypatch.setattr(
            PersonalizationCandidate, "predict", Mock(side_effect=ValueError("test prediction"))
        )
    else:
        database.execute("""CREATE TRIGGER test_shadow_failure BEFORE INSERT
            ON personalization_shadow_predictions BEGIN SELECT RAISE(ABORT, 'test storage'); END""")
        database.commit()
    before = _snapshot(database)
    result = _observer(database, tmp_path).execute(as_of=NOW)
    assert result.failed == 1 and result.stored == 0
    assert "Hunter unchanged" in caplog.text
    assert _snapshot(database) == before
    assert database.execute(
        "SELECT COUNT(*) FROM personalization_shadow_predictions"
    ).fetchone() == (0,)
    assert not database.in_transaction
    assert not _service(database).execute(enabled_cities=("Экибастуз",), as_of=NOW)


@pytest.mark.parametrize("failure", ["json", "missing", "identity", "feature", "version"])
def test_malformed_frozen_evidence_is_skipped_without_fabrication(
    database: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    artifact = _selected(tmp_path)
    repository = SQLiteShadowPredictionRepository(database)
    (source,) = repository.pending_current(artifact.artifact_id)
    provenance = json.loads(source.provenance_json)
    if failure == "json":
        raw = "{bad"
    else:
        if failure == "missing":
            del provenance["evaluation_evidence"]
        elif failure == "identity":
            provenance["evaluation_evidence"]["candidate"]["listing_id"] = "wrong"
        elif failure == "feature":
            provenance["evaluation_evidence"]["candidate"]["asking_price_minor"] = "wrong"
        else:
            provenance["evaluation_evidence"]["schema_version"] = "999"
        raw = json.dumps(provenance)
    monkeypatch.setattr(
        repository, "pending_current", lambda _id: (replace(source, provenance_json=raw),)
    )
    before = _snapshot(database)
    result = ObserveShadowPersonalization(
        PersonalizationArtifactStore(tmp_path), repository
    ).execute(as_of=NOW)
    assert result.stored == 0 and result.failed == 1
    assert repository.for_evaluation(source.deal_evaluation_id) == ()
    assert _snapshot(database) == before


def test_frozen_features_human_targets_and_exact_historical_binding(
    database: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    artifact = _selected(tmp_path)
    repository = SQLiteShadowPredictionRepository(database)
    (source,) = repository.pending_current(artifact.artifact_id)
    builder = BuildPersonalizationDataset(SQLitePersonalizationRepository(database))
    assert builder.execute(cutoff=NOW).examples == ()
    # Mutable inputs now disagree with evaluation-time evidence.
    database.execute("UPDATE advertisements SET current_price_minor = 1, title = 'changed'")
    database.execute("UPDATE market_summaries SET asking_price_minor = 1, cpu = 'changed'")
    database.commit()
    assert _observer(database, tmp_path).execute(as_of=NOW).stored == 1
    database.execute(
        """INSERT INTO listing_label_events
        (listing_id, label, reason_code, labelled_at, deal_evaluation_id)
        VALUES ('target', 'bad', 'other', ?, ?)""",
        ((NOW + timedelta(seconds=1)).isoformat(), source.deal_evaluation_id),
    )
    database.commit()
    (example,) = builder.execute(cutoff=NOW + timedelta(seconds=2)).examples
    assert example.target == ListingLabel.BAD
    assert example.features.asking_price_minor == 100_000
    expected = artifact.candidate.predict(example.features)
    (record,) = repository.for_evaluation(example.deal_evaluation_id)
    assert record.predicted_class == "hot"  # Explicit HUMAN Bad remains the only target.
    assert (record.hot, record.potential, record.ordinary, record.bad) == expected.probabilities
    assert _service(database).execute(
        enabled_cities=("Экибастуз",), as_of=NOW + timedelta(seconds=3)
    )
    (new_source,) = repository.pending_current(artifact.artifact_id)
    assert new_source.deal_evaluation_id != source.deal_evaluation_id
    assert _observer(database, tmp_path).execute(as_of=NOW + timedelta(seconds=4)).stored == 1
    assert repository.for_evaluation(source.deal_evaluation_id) == (record,)
    joined = database.execute(
        """SELECT h.label, p.predicted_class FROM listing_label_events h
        JOIN personalization_shadow_predictions p ON p.deal_evaluation_id = h.deal_evaluation_id
        WHERE p.artifact_id = ?""",
        (artifact.artifact_id,),
    ).fetchall()
    assert joined == [("bad", "hot")]


def test_filtered_seller_evaluation_never_reaches_prediction(
    database: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    _selected(tmp_path)
    database.execute("UPDATE advertisements SET eligibility_status = 'filtered_blacklist'")
    database.commit()
    assert _service(database).execute(enabled_cities=("Экибастуз",), as_of=NOW)
    assert _observer(database, tmp_path).execute(as_of=NOW).stored == 0


def test_one_bad_evaluation_does_not_block_other_rows(
    database: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    artifact = _selected(tmp_path)
    _insert(database, "second", price=100_000, detail=True)
    assert _service(database).execute(enabled_cities=("Экибастуз",), as_of=NOW)
    repository = SQLiteShadowPredictionRepository(database)
    first, second = repository.pending_current(artifact.artifact_id)
    monkeypatch.setattr(
        repository,
        "pending_current",
        lambda _id: (
            replace(first, provenance_json="{bad"),
            second,
        ),
    )
    result = ObserveShadowPersonalization(
        PersonalizationArtifactStore(tmp_path), repository
    ).execute(as_of=NOW)
    assert result.stored == result.failed == 1
    assert repository.for_evaluation(first.deal_evaluation_id) == ()
    assert len(repository.for_evaluation(second.deal_evaluation_id)) == 1


@pytest.mark.parametrize("mutation", ["update", "delete", "replace_id", "replace_key", "upsert"])
def test_sql_append_only_guards_even_without_recursive_triggers(
    database: sqlite3.Connection,
    tmp_path: Path,
    mutation: str,
) -> None:
    _selected(tmp_path)
    assert _observer(database, tmp_path).execute(as_of=NOW).stored == 1
    record = database.execute("SELECT * FROM personalization_shadow_predictions").fetchone()
    assert database.execute("PRAGMA recursive_triggers").fetchone() == (0,)
    table = "personalization_shadow_predictions"
    with pytest.raises(sqlite3.IntegrityError), database:
        if mutation == "update":
            database.execute(f"UPDATE {table} SET predicted_at = 'changed'")
        elif mutation == "delete":
            database.execute(f"DELETE FROM {table}")
        elif mutation == "replace_id":
            database.execute(
                f"INSERT OR REPLACE INTO {table} VALUES ({','.join('?' * 12)})", record
            )
        else:
            suffix = (
                ""
                if mutation == "replace_key"
                else (
                    " ON CONFLICT(artifact_id, deal_evaluation_id) DO UPDATE"
                    " SET predicted_at = excluded.predicted_at"
                )
            )
            database.execute(
                f"INSERT OR REPLACE INTO {table} VALUES ({','.join('?' * 12)})" + suffix,
                (None, *record[1:]),
            )
    assert database.execute(f"SELECT * FROM {table}").fetchone() == record


@pytest.mark.parametrize(
    "field,value",
    [
        ("listing_id", "wrong"),
        ("deal_evaluation_id", 999),
        ("artifact_id", "wrong"),
        ("artifact_schema_version", "999"),
        ("feature_schema_version", "999"),
        ("predicted_class", "bad"),
        ("hot", -0.5),
        ("potential", 1.1),
        ("ordinary", float("nan")),
        ("bad", float("inf")),
        ("hot", 0.2),
    ],
)
def test_sql_identity_probabilities_class_and_version_integrity(
    database: sqlite3.Connection,
    tmp_path: Path,
    field: str,
    value: object,
) -> None:
    artifact = _selected(tmp_path)
    (source,) = SQLiteShadowPredictionRepository(database).pending_current(artifact.artifact_id)
    features = extract_personalization_features(
        source.evaluation, json.loads(source.provenance_json)["evaluation_evidence"]
    )
    prediction = artifact.candidate.predict(features)
    row: dict[str, object] = dict(
        deal_evaluation_id=source.deal_evaluation_id,
        listing_id=source.listing_id,
        artifact_id=artifact.artifact_id,
        artifact_schema_version="1",
        feature_schema_version="1",
        predicted_class="hot",
        hot=prediction.probabilities[0],
        potential=prediction.probabilities[1],
        ordinary=prediction.probabilities[2],
        bad=prediction.probabilities[3],
        predicted_at=NOW.isoformat(),
    )
    row[field] = value
    with pytest.raises(sqlite3.IntegrityError), database:
        database.execute(
            f"INSERT INTO personalization_shadow_predictions ({','.join(row)}) "
            f"VALUES ({','.join('?' * len(row))})",
            tuple(row.values()),
        )
    assert database.execute(
        "SELECT COUNT(*) FROM personalization_shadow_predictions"
    ).fetchone() == (0,)


def test_upgrade_from_0014_keeps_evidence_and_human_history(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "upgrade.sqlite3")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("CREATE TABLE schema_migrations(version TEXT PRIMARY KEY)")
    for migration in sorted(
        (ROOT / "src/ai_laptop_hunter/infrastructure/migrations").glob("*.sql")
    ):
        if migration.name.startswith("0015_"):
            break
        connection.executescript(migration.read_text(encoding="utf-8"))
        connection.execute("INSERT INTO schema_migrations VALUES (?)", (migration.name,))
        connection.commit()
    try:
        _setup(connection)
        # Preserve a historical v14 evaluation; the current evaluator requires v16.
        seed = initialize_database(tmp_path / "seed-current.sqlite3")
        try:
            _setup(seed)
            _service(seed).execute(enabled_cities=("Экибастуз",), as_of=NOW)
            for table in ("deal_evaluation_batches", "deal_evaluations"):
                cursor = seed.execute(f"SELECT * FROM {table}")
                names = ", ".join(column[0] for column in cursor.description)
                rows = cursor.fetchall()
                placeholders = ", ".join("?" for _ in cursor.description)
                connection.executemany(
                    f"INSERT INTO {table} ({names}) VALUES ({placeholders})", rows
                )
        finally:
            seed.close()
        evaluation_id = connection.execute("SELECT id FROM deal_evaluations").fetchone()[0]
        connection.execute(
            """INSERT INTO listing_label_events
            (listing_id, label, reason_code, labelled_at, deal_evaluation_id)
            VALUES ('target', 'bad', 'other', ?, ?)""",
            (NOW.isoformat(), evaluation_id),
        )
        connection.commit()
        before = _snapshot(connection)
        historical_columns = {
            table: ", ".join(row[1] for row in connection.execute(f"PRAGMA table_info({table})"))
            for table in before
        }
        apply_migrations(connection)
        apply_migrations(connection)
        assert {
            table: connection.execute(f"SELECT {columns} FROM {table}").fetchall()
            for table, columns in historical_columns.items()
        } == before
        assert connection.execute(
            "SELECT COUNT(*) FROM personalization_shadow_predictions"
        ).fetchone() == (0,)
        _selected(tmp_path)
        assert _observer(connection, tmp_path).execute(as_of=NOW).stored == 1
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


@pytest.mark.parametrize("failure", [None, "missing", "corrupt", "incompatible", "unexpected"])
def test_real_worker_hook_after_notifications_and_on_unchanged_batch(
    database: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str | None,
) -> None:
    artifact = _selected(tmp_path)
    model = tmp_path / "personalization/artifacts" / f"{artifact.artifact_id}.json"
    if failure == "missing":
        model.unlink()
    elif failure == "corrupt":
        model.write_bytes(b"{bad")
    elif failure == "incompatible":
        model.write_bytes(
            artifact.canonical_bytes.replace(
                b'"feature_schema_version":"1"', b'"feature_schema_version":"999"'
            )
        )
    before = _snapshot(database)
    monkeypatch.setattr(runtime_module, "datetime", Mock(now=Mock(return_value=NOW)))
    runtime = DealEvaluationRuntime(
        tmp_path / "application.sqlite3",
        ROOT / "resources/deal_policy.v1.json",
        ROOT / "resources/hardware_catalog.v1.json",
        ("Экибастуз",),
        application_data=tmp_path,
    )
    original = ObserveShadowPersonalization.execute
    calls = []

    def observe_then_stop(
        self: ObserveShadowPersonalization, **kwargs: Any
    ) -> ShadowObservationResult:
        try:
            assert _snapshot(database) == before
            calls.append(1)
            if failure == "unexpected":
                raise RuntimeError("test observer boundary")
            return original(self, **kwargs)
        finally:
            runtime._stop.set()

    monkeypatch.setattr(ObserveShadowPersonalization, "execute", observe_then_stop)
    runtime._wake.set()
    runtime._run()  # Real worker path and real thread-confined DB, one bounded run.
    assert calls == [1]
    assert _snapshot(database) == before
    assert database.execute(
        "SELECT COUNT(*) FROM personalization_shadow_predictions"
    ).fetchone() == (int(failure is None),)
    runtime._stop.clear()
    runtime._wake.set()
    runtime._run()  # Restart uses the same exact persisted evaluation, no duplicate.
    assert calls == [1, 1]
    assert _snapshot(database) == before
    assert database.execute(
        "SELECT COUNT(*) FROM personalization_shadow_predictions"
    ).fetchone() == (int(failure is None),)


def test_shadow_inference_in_cold_process_without_training_imports(
    database: sqlite3.Connection,
    tmp_path: Path,
) -> None:
    _selected(tmp_path)
    script = textwrap.dedent("""
        import importlib.abc
        import sys
        from datetime import datetime
        from pathlib import Path
        forbidden = {"sklearn", "numpy", "scipy", "joblib", "threadpoolctl", "narwhals"}
        class Guard(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if (fullname.split(".")[0] in forbidden
                        or fullname.endswith("personalization_training")):
                    raise AssertionError("Training import attempted: " + fullname)
                return None
        sys.meta_path.insert(0, Guard())
        sys.path.insert(0, sys.argv[1])
        from ai_laptop_hunter.application.shadow_personalization import ObserveShadowPersonalization
        from ai_laptop_hunter.application.deal_evaluation_runtime import DealEvaluationRuntime
        from ai_laptop_hunter.infrastructure.personalization_artifacts import (
            PersonalizationArtifactStore,
        )
        from ai_laptop_hunter.infrastructure.repositories.shadow_predictions import (
            SQLiteShadowPredictionRepository,
        )
        from ai_laptop_hunter.infrastructure.sqlite import initialize_database
        root = Path(sys.argv[2])
        connection = initialize_database(root / "application.sqlite3")
        result = ObserveShadowPersonalization(PersonalizationArtifactStore(root),
                    SQLiteShadowPredictionRepository(connection)).execute(as_of=datetime.fromisoformat(sys.argv[3]))
        assert result.stored == 1 and result.failed == 0
        assert not forbidden.intersection(sys.modules)
        assert "ai_laptop_hunter.application.personalization_training" not in sys.modules
        connection.close()
    """)
    completed = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            script,
            str(ROOT / "src"),
            str(tmp_path),
            NOW.isoformat(),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert database.execute(
        "SELECT COUNT(*) FROM personalization_shadow_predictions"
    ).fetchone() == (1,)


def test_shadow_bad_prediction_cannot_change_hot_transition_or_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = _result()
    artifact = PersonalizationArtifact.from_training_result(
        replace(result, candidate=replace(result.candidate, intercepts=(-10.0, 10.0)))
    )
    store = PersonalizationArtifactStore(tmp_path)
    store.save(artifact)
    store.select(artifact.artifact_id)
    paths = (tmp_path / "baseline.sqlite3", tmp_path / "observed.sqlite3")
    connections = [initialize_database(path) for path in paths]
    monkeypatch.setattr(runtime_module, "datetime", Mock(now=Mock(return_value=NOW)))
    original = ObserveShadowPersonalization.execute
    notifications = []
    try:
        for index, (path, connection) in enumerate(zip(paths, connections, strict=True)):
            _setup(connection)
            for extra in range(4, 8):
                _insert(connection, f"comparable-{extra}", price=144_000)
            snapshot_id = connection.execute(
                "SELECT current_snapshot_id FROM advertisements WHERE listing_id = 'target'"
            ).fetchone()[0]
            _condition_analysis(connection, snapshot_id, "полностью исправен")
            runtime = DealEvaluationRuntime(
                path,
                ROOT / "resources/deal_policy.v1.json",
                ROOT / "resources/hardware_catalog.v1.json",
                ("Экибастуз",),
                on_notifications_created=lambda: notifications.append(1),
                application_data=tmp_path,
            )

            def stop_after_observe(
                self: ObserveShadowPersonalization,
                current_connection: sqlite3.Connection = connection,
                current_index: int = index,
                current_runtime: DealEvaluationRuntime = runtime,
                **kwargs: Any,
            ) -> ShadowObservationResult:
                try:
                    # Notification intents/callback exist before optional inference.
                    assert notifications
                    assert current_connection.execute(
                        "SELECT COUNT(*) FROM notifications WHERE notification_type = 'deal_hot'"
                    ).fetchone() == (2,)
                    if current_index == 0:
                        return ShadowObservationResult()
                    return original(self, **kwargs)
                finally:
                    current_runtime._stop.set()

            monkeypatch.setattr(ObserveShadowPersonalization, "execute", stop_after_observe)
            runtime._wake.set()
            runtime._run()
        baseline, observed = connections
        assert notifications == [1, 1]
        assert _snapshot(baseline) == _snapshot(observed)
        assert observed.execute("SELECT band FROM deal_evaluations").fetchone() == ("hot",)
        assert observed.execute(
            "SELECT predicted_class FROM personalization_shadow_predictions"
        ).fetchone() == ("bad",)
        assert _service(baseline)._evaluations.page_opportunities("hot") == (
            _service(observed)._evaluations.page_opportunities("hot")
        )
    finally:
        for connection in connections:
            connection.close()

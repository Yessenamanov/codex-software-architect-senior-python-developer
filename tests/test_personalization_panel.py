"""Real local lifecycle, immutable metadata and HUMAN health through offscreen Qt."""

from __future__ import annotations

import os
import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from test_deal_evaluation_persistence import NOW
from test_personalization_artifacts import _result
from test_personalization_dataset import database as database  # noqa: F401
from test_personalization_health import _shadow
from test_rating_feedback import _prepare

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton

from ai_laptop_hunter.application.local_settings import (
    LocalSettingsService,
    PersonalizationPreferences,
)
from ai_laptop_hunter.application.personalization_artifact import PersonalizationArtifact
from ai_laptop_hunter.application.personalization_health import EvaluateProspectiveShadowHealth
from ai_laptop_hunter.application.personalization_metrics import evaluate_personalization
from ai_laptop_hunter.application.personalization_model import PersonalizationCandidate
from ai_laptop_hunter.domain.personalization import ListingLabel, TargetDistribution
from ai_laptop_hunter.infrastructure.personalization_artifacts import (
    PersonalizationArtifactStore,
    PersonalizationStoreError,
)
from ai_laptop_hunter.infrastructure.repositories.personalization import (
    SQLitePersonalizationRepository,
)
from ai_laptop_hunter.infrastructure.sqlite import initialize_database
from ai_laptop_hunter.presentation.display import format_datetime
from ai_laptop_hunter.presentation.personalization_panel import PersonalizationPanel


def _text(panel: PersonalizationPanel, name: str) -> str:
    label = panel.findChild(QLabel, name)
    assert label is not None
    return label.text()


def _button(panel: PersonalizationPanel, name: str) -> QPushButton:
    button = panel.findChild(QPushButton, name)
    assert button is not None
    return button


def _choose(panel: PersonalizationPanel, artifact_id: str) -> None:
    combo = panel.findChild(QComboBox, "personalizationArtifacts")
    assert combo is not None
    combo.setCurrentIndex(combo.findData(artifact_id))


def _panel(tmp_path: Path, connection: sqlite3.Connection) -> PersonalizationPanel:
    return PersonalizationPanel(
        PersonalizationArtifactStore(tmp_path),
        EvaluateProspectiveShadowHealth(SQLitePersonalizationRepository(connection)),
        LocalSettingsService(Path("config/default.toml"), tmp_path / "local.toml", tmp_path),
        ranking_enabled=False,
    )


@pytest.fixture(autouse=True)
def qt_application() -> QApplication:
    existing = QApplication.instance()
    return existing if isinstance(existing, QApplication) else QApplication([])


def test_empty_panel_has_no_implicit_selection_and_disabled_actions(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "empty.sqlite3")
    try:
        panel = _panel(tmp_path, connection)
        assert "не выбрана" in _text(panel, "personalizationSelection")
        assert "пока нет" in _text(panel, "personalizationCandidate")
        assert "выключен" in _text(panel, "personalizationRanking")
        assert not _button(panel, "personalizationSelect").isEnabled()
        assert not _button(panel, "personalizationRollback").isEnabled()
        assert "Предыдущего выбора нет" in _button(panel, "personalizationRollback").toolTip()
        assert not (tmp_path / "personalization").exists()
        panel.close()
    finally:
        connection.close()


def test_explicit_select_refresh_and_rollback_reuse_store_without_enabling_ranking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = initialize_database(tmp_path / "lifecycle.sqlite3")
    store = PersonalizationArtifactStore(tmp_path)
    first = store.save(PersonalizationArtifact.from_training_result(_result()))
    second = store.save(PersonalizationArtifact.from_training_result(
        replace(_result(), dataset_fingerprint="b" * 64)
    ))
    select = Mock(wraps=store.select)
    rollback = Mock(wraps=store.rollback)
    monkeypatch.setattr(PersonalizationArtifactStore, "select", lambda _self, value: select(value))
    monkeypatch.setattr(PersonalizationArtifactStore, "rollback", lambda _self: rollback())
    try:
        panel = _panel(tmp_path, connection)
        combo = panel.findChild(QComboBox, "personalizationArtifacts")
        assert combo is not None and combo.count() == 3
        assert combo.currentData() is None
        assert {combo.itemData(i) for i in (1, 2)} == {first, second}
        _choose(panel, first)
        select.assert_not_called()
        assert store.selection().selected_artifact_id is None
        _button(panel, "personalizationSelect").click()
        select.assert_called_once_with(first)
        assert first[:12] in _text(panel, "personalizationSelection")
        assert "выбрана явно" in _text(panel, "personalizationStatus")
        assert "Оценок для обучения: 2" in _text(panel, "personalizationTraining")
        assert "Для проверки: 0" in _text(panel, "personalizationTraining")
        assert "Данных для персонализации: пока мало" in _text(panel, "personalizationTraining")
        assert format_datetime("2026-09-01T00:00:00+00:00") in _text(
            panel, "personalizationTraining"
        )
        assert "Выгодное 1, Перспективное 0, Обычное 0, Невыгодное 1" in _text(
            panel, "personalizationTraining"
        )
        assert "Недостаточно данных" in _text(panel, "personalizationHoldout")
        assert "Пригодных оценок: 0" in _text(panel, "personalizationHealth")
        assert "Недостаточно данных" in _text(panel, "personalizationHealth")
        visible = " ".join(label.text() for label in panel.findChildren(QLabel))
        for internal in ("HUMAN", "shadow", "TRAIN", "HOLDOUT", "technical_only", "Hot", "Bad"):
            assert internal not in visible
        assert "2026-09-01T" not in visible
        _choose(panel, first)
        assert not _button(panel, "personalizationSelect").isEnabled()
        _choose(panel, second)
        _button(panel, "personalizationSelect").click()
        _button(panel, "personalizationRollback").click()
        rollback.assert_called_once()
        assert store.selection().selected_artifact_id == first
        assert "восстановлен" in _text(panel, "personalizationStatus")
        _button(panel, "personalizationRollback").click()
        assert "не выбрана" in _text(panel, "personalizationSelection")
        assert not _button(panel, "personalizationRollback").isEnabled()
        assert set(store.list_ids()) == {first, second}
        assert "выключен" in _text(panel, "personalizationRanking")
        assert not (tmp_path / "local.toml").exists()
        panel.close()
    finally:
        connection.close()


@pytest.mark.parametrize("damage", [
    "selection", "missing", "corrupt", "incompatible", "history", "deep_selection", "deep_artifact",
])
def test_broken_optional_state_is_read_only_and_controls_fail_closed(
    tmp_path: Path, damage: str
) -> None:
    connection = initialize_database(tmp_path / "broken.sqlite3")
    store = PersonalizationArtifactStore(tmp_path)
    artifact_id = store.save(PersonalizationArtifact.from_training_result(_result()))
    store.select(artifact_id)
    state = tmp_path / "personalization/selection.json"
    artifact_path = tmp_path / f"personalization/artifacts/{artifact_id}.json"
    if damage == "selection":
        state.write_text("broken", encoding="utf-8")
    elif damage == "deep_selection":
        state.write_text("[" * 10000 + "0" + "]" * 10000, encoding="utf-8")
    elif damage == "deep_artifact":
        artifact_path.write_text("[" * 10000 + "0" + "]" * 10000, encoding="utf-8")
    elif damage == "missing":
        artifact_path.unlink()
    elif damage == "corrupt":
        artifact_path.write_text("corrupt", encoding="utf-8")
    elif damage == "incompatible":
        artifact_path.write_bytes(artifact_path.read_bytes().replace(b'"schema_version":"1"',
                                                                    b'"schema_version":"99"'))
    else:
        state.write_bytes(state.read_bytes().replace(b'"history":[null]', b'"history":[]'))
    before = state.read_bytes()
    try:
        panel = _panel(tmp_path, connection)
        assert "повреждены" in _text(panel, "personalizationSelection")
        assert not _button(panel, "personalizationRollback").isEnabled()
        assert not _button(panel, "personalizationSelect").isEnabled()
        panel.refresh()
        assert state.read_bytes() == before
        assert connection.execute("SELECT COUNT(*) FROM advertisements").fetchone() == (0,)
        panel.close()
    finally:
        connection.close()


def test_corrupt_candidate_cannot_be_selected_and_action_revalidates_missing_file(
    tmp_path: Path,
) -> None:
    connection = initialize_database(tmp_path / "candidate.sqlite3")
    store = PersonalizationArtifactStore(tmp_path)
    artifact_id = store.save(PersonalizationArtifact.from_training_result(_result()))
    path = tmp_path / f"personalization/artifacts/{artifact_id}.json"
    raw = path.read_bytes()
    path.write_text("corrupt", encoding="utf-8")
    try:
        panel = _panel(tmp_path, connection)
        _choose(panel, artifact_id)
        assert not _button(panel, "personalizationSelect").isEnabled()
        assert "повреждены" in _text(panel, "personalizationCandidate")
        path.write_bytes(raw)
        panel.refresh()
        _choose(panel, artifact_id)
        assert _button(panel, "personalizationSelect").isEnabled()
        path.unlink()
        _button(panel, "personalizationSelect").click()
        assert "не выбрана" in _text(panel, "personalizationStatus")
        assert not (tmp_path / "personalization/selection.json").exists()
        panel.close()
    finally:
        connection.close()


def test_holdout_and_health_show_real_human_metrics_with_no_writes_or_prediction(
    database: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    metrics = evaluate_personalization((ListingLabel.BAD,), (ListingLabel.HOT,))
    artifact = PersonalizationArtifact.from_training_result(replace(
        _result(), holdout_count=1, holdout_class_counts=TargetDistribution(bad=1),
        baseline_metrics=metrics, model_metrics=metrics,
    ))
    store = PersonalizationArtifactStore(tmp_path)
    store.save(artifact)
    store.select(artifact.artifact_id)
    _shadow(database, artifact_id=artifact.artifact_id, predicted_at=NOW + timedelta(days=1))
    # Latest HUMAN relabel is Hot; health must not use earlier Bad or the system band.
    predict = Mock(side_effect=AssertionError("Generic refresh must not predict"))
    monkeypatch.setattr(PersonalizationCandidate, "predict", predict)
    writes = database.total_changes
    before = (tmp_path / "personalization/selection.json").read_bytes()
    from ai_laptop_hunter.presentation import personalization_panel as panel_module

    clock = Mock(wraps=datetime)
    clock.now.return_value = NOW + timedelta(days=10)
    monkeypatch.setattr(panel_module, "datetime", clock)
    panel = _panel(tmp_path, database)
    try:
        panel.refresh()
        assert "Противоположных оценок: 1 (доля 1.000)" in _text(panel, "personalizationHoldout")
        assert "Пригодных оценок: 1" in _text(panel, "personalizationHealth")
        assert "Доля совпадений: 1.000" in _text(panel, "personalizationHealth")
        assert "Средний F1 по категориям: 0.250" in _text(panel, "personalizationHealth")
        assert "Противоположных оценок: 0 (доля 0.000)" in _text(panel, "personalizationHealth")
        predict.assert_not_called()
        assert database.total_changes == writes
        assert (tmp_path / "personalization/selection.json").read_bytes() == before
        from ai_laptop_hunter.presentation.theme import apply_application_theme

        application = QApplication.instance()
        assert isinstance(application, QApplication)
        apply_application_theme(application, Path("resources/fonts/Inter-Variable.ttf"))
        panel.resize(760, 520)
        panel.show()
        application.processEvents()
        assert panel.grab().save(str(tmp_path / "stage10-personalization.png"))
    finally:
        panel.close()


def test_runtime_and_persisted_ranking_are_distinguished(tmp_path: Path) -> None:
    connection = initialize_database(tmp_path / "ranking.sqlite3")
    service = LocalSettingsService(Path("config/default.toml"), tmp_path / "local.toml", tmp_path)
    service.save_personalization(PersonalizationPreferences(True))
    try:
        panel = _panel(tmp_path, connection)
        assert "текущем запуске: выключен" in _text(panel, "personalizationRanking")
        assert "Сохранено для запуска: включён" in _text(panel, "personalizationRanking")
        assert "Требуется перезапуск" in _text(panel, "personalizationRanking")
        panel.close()
    finally:
        connection.close()


def test_rollback_failure_is_reported_without_deleting_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = initialize_database(tmp_path / "rollback.sqlite3")
    store = PersonalizationArtifactStore(tmp_path)
    artifact_id = store.save(PersonalizationArtifact.from_training_result(_result()))
    store.select(artifact_id)
    monkeypatch.setattr(PersonalizationArtifactStore, "rollback", Mock(
        side_effect=PersonalizationStoreError("state changed")
    ))
    try:
        panel = _panel(tmp_path, connection)
        _button(panel, "personalizationRollback").click()
        assert "Откат не выполнен" in _text(panel, "personalizationStatus")
        assert store.list_ids() == (artifact_id,)
        panel.close()
    finally:
        connection.close()


@pytest.mark.parametrize("state", ["no_labels", "no_shadows", "health_unavailable"])
def test_health_empty_and_failure_states_do_not_invent_metrics(tmp_path: Path, state: str) -> None:
    connection = initialize_database(tmp_path / "health.sqlite3")
    _prepare(connection)
    store = PersonalizationArtifactStore(tmp_path)
    artifact_id = store.save(PersonalizationArtifact.from_training_result(_result()))
    store.select(artifact_id)
    if state == "no_labels":
        _shadow(connection, artifact_id=artifact_id)
    elif state == "health_unavailable":
        connection.execute("ALTER TABLE personalization_shadow_predictions RENAME TO unavailable")
    try:
        panel = _panel(tmp_path, connection)
        health = _text(panel, "personalizationHealth")
        if state == "health_unavailable":
            assert "данные недоступны" in health
        else:
            assert "Пригодных оценок: 0" in health
            assert "Недостаточно данных" in health
        assert "Доля совпадений:" not in health
        assert artifact_id[:12] in _text(panel, "personalizationSelection")
        assert _button(panel, "personalizationRollback").isEnabled()
        panel.close()
    finally:
        connection.close()

"""Offline training dependencies stay outside desktop imports and package installs."""

from __future__ import annotations

import re
import subprocess
import sys
import textwrap
import tomllib
from dataclasses import fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from ai_laptop_hunter.application.personalization_artifact import PersonalizationArtifact
from ai_laptop_hunter.application.personalization_encoding import PersonalizationFeatureEncoder
from ai_laptop_hunter.application.personalization_training import (
    LogisticHyperparameters,
    PersonalizationCandidate,
    PersonalizationTrainingResult,
    TrainingReadiness,
)
from ai_laptop_hunter.domain.personalization import (
    ListingLabel,
    PersonalizationFeatures,
    TargetDistribution,
)

ROOT = Path(__file__).resolve().parents[1]


def test_durable_artifact_load_and_predict_without_training_or_database_imports(
    tmp_path: Path,
) -> None:
    values: dict[str, Any] = {field.name: None for field in fields(PersonalizationFeatures)}
    values.update(liquidity="unknown", condition_confidence="low", condition_risk="unknown",
                  seller_risk="unknown", city_key="ekibastuz", condition_signals=(),
                  condition_reason_codes=(), condition_conflicts=())
    features = PersonalizationFeatures(**values)
    encoder = PersonalizationFeatureEncoder.fit((features,))
    zeros = (0.0,) * len(encoder.feature_names)
    candidate = PersonalizationCandidate(encoder, (ListingLabel.HOT, ListingLabel.BAD),
                                         (zeros, zeros), (0.0, 0.0))
    # Exercise disk load in an isolated interpreter with imports blocked before application imports.
    result = PersonalizationTrainingResult(
        "1", "1", "1", "a" * 64, datetime(2026, 9, 1, tzinfo=UTC), 2, 0,
        TargetDistribution(hot=1, bad=1), TargetDistribution(),
        TrainingReadiness.TECHNICAL_ONLY, ListingLabel.HOT, None, None,
        candidate, LogisticHyperparameters(),
        (("scikit-learn", "1.9.1"), ("numpy", "2"), ("scipy", "1")),
    )
    artifact = PersonalizationArtifact.from_training_result(result)
    path = tmp_path / "model.json"
    path.write_bytes(artifact.canonical_bytes)
    script = textwrap.dedent(
        """
        import importlib.abc
        import sys
        from dataclasses import fields
        from pathlib import Path

        forbidden = {"sklearn", "numpy", "scipy", "joblib", "threadpoolctl", "narwhals",
                     "sqlite3", "sqlalchemy"}
        class Guard(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if fullname.split(".")[0] in forbidden:
                    raise AssertionError("Forbidden import: " + fullname)
                return None
        assert not forbidden.intersection(sys.modules)
        sys.meta_path.insert(0, Guard())
        sys.path.insert(0, sys.argv[1])
        from ai_laptop_hunter.application.personalization_artifact import PersonalizationArtifact
        from ai_laptop_hunter.domain.personalization import PersonalizationFeatures
        values = {field.name: None for field in fields(PersonalizationFeatures)}
        values.update(liquidity="unknown", condition_confidence="low",
                      condition_risk="unknown", seller_risk="unknown", city_key="ekibastuz",
                      condition_signals=(), condition_reason_codes=(), condition_conflicts=())
        loaded = PersonalizationArtifact.from_bytes(Path(sys.argv[2]).read_bytes())
        prediction = loaded.candidate.predict(PersonalizationFeatures(**values))
        assert prediction.probabilities == (0.5, 0.0, 0.0, 0.5)
        explanation = loaded.candidate.explain(PersonalizationFeatures(**values))
        assert explanation.prediction == prediction
        assert all(row.logit == row.intercept + sum(row.contributions)
                   for row in explanation.classes)
        assert not forbidden.intersection(sys.modules)
        """
    )
    completed = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(ROOT / "src"), str(path)],
        cwd=tmp_path, capture_output=True, text=True, timeout=30, check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


@pytest.mark.parametrize(
    "module",
    [
        "ai_laptop_hunter.presentation.main",
        "ai_laptop_hunter.presentation.personalization_panel",
        "ai_laptop_hunter.application.personalization_training",
        "ai_laptop_hunter.application.personalization_maintenance",
        "ai_laptop_hunter.application.personalization_health",
        "ai_laptop_hunter.application.shadow_personalization",
        "ai_laptop_hunter.application.deal_evaluation_runtime",
        "ai_laptop_hunter.application.collector_runtime",
        "ai_laptop_hunter.infrastructure.repositories.rating_feedback",
        "ai_laptop_hunter.infrastructure.repositories.personalization",
    ],
)
def test_desktop_and_candidate_work_without_training_imports(module: str, tmp_path: Path) -> None:
    script = textwrap.dedent(
        """
        import importlib.abc
        import importlib.util
        import sys

        forbidden = {"sklearn", "numpy", "scipy", "joblib", "threadpoolctl", "narwhals"}
        blocked = []

        class TrainingImportGuard(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if fullname.split(".")[0] in forbidden:
                    blocked.append(fullname)
                    raise AssertionError("Training import attempted: " + fullname)
                return None

        assert not forbidden.intersection(sys.modules)
        sys.meta_path.insert(0, TrainingImportGuard())
        sys.path.insert(0, sys.argv[1])
        module = importlib.import_module(sys.argv[2])
        if sys.argv[2] not in {
            "ai_laptop_hunter.application.personalization_training",
            "ai_laptop_hunter.application.personalization_maintenance",
        }:
            assert "ai_laptop_hunter.application.personalization_training" not in sys.modules
            assert "ai_laptop_hunter.application.personalization_maintenance" not in sys.modules
        if sys.argv[2] == "ai_laptop_hunter.application.personalization_training":
            from dataclasses import fields
            from ai_laptop_hunter.domain.personalization import PersonalizationFeatures

            values = {field.name: None for field in fields(PersonalizationFeatures)}
            values.update(
                liquidity="unknown", condition_confidence="low",
                condition_risk="unknown", seller_risk="unknown", city_key="ekibastuz",
                condition_signals=(), condition_reason_codes=(), condition_conflicts=(),
            )
            features = PersonalizationFeatures(**values)
            encoder = module.PersonalizationFeatureEncoder.fit((features,))
            zeros = (0.0,) * len(encoder.feature_names)
            candidate = module.PersonalizationCandidate(
                encoder, module.PERSONALIZATION_TARGET_ORDER, (zeros,) * 4, (0.0,) * 4
            )
            prediction = candidate.predict(features)
            assert prediction.probabilities == (0.25,) * 4
            assert prediction.predicted_class.value == "hot"
        assert not blocked
        assert not forbidden.intersection(sys.modules)
        """
    )
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(ROOT / "src"), module],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_training_extra_is_quality_only_not_a_windows_package_dependency() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    extras = project["optional-dependencies"]
    assert extras["training"] == ["scikit-learn==1.9.1"]
    runtime_requirements = project["dependencies"] + sum(
        (extras[name] for name in ("notifications", "ocr", "package")), []
    )
    assert not any(
        re.split(r"[<>=!~;\[\s]", requirement, maxsplit=1)[0].replace("_", "-").lower()
        == "scikit-learn"
        for requirement in runtime_requirements
    )
    install_pattern = r'python -m pip install -e "\.\[([^\]]+)\]"'
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    job_parts = re.split(r"^  ([\w-]+):\s*$", workflow, flags=re.MULTILINE)
    jobs = dict(zip(job_parts[1::2], job_parts[2::2], strict=True))
    quality_installs = re.findall(install_pattern, jobs["quality"])
    assert quality_installs == ["notifications,training,dev"]
    package_installs: list[str] = []
    for name in ("windows-package.yml", "build-windows-release.yml", "release-windows.yml"):
        source = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
        installs = re.findall(install_pattern, source)
        assert installs, f"No editable package install found in {name}"
        package_installs.extend(installs)
    assert package_installs == ["notifications,ocr,package"] * 3


def test_product_ui_lifecycle_settings_and_label_save_without_training_imports(
    tmp_path: Path,
) -> None:
    from test_personalization_artifacts import _result
    from test_rating_feedback import _prepare

    from ai_laptop_hunter.infrastructure.personalization_artifacts import (
        PersonalizationArtifactStore,
    )
    from ai_laptop_hunter.infrastructure.sqlite import initialize_database

    artifact = PersonalizationArtifact.from_training_result(_result())
    store = PersonalizationArtifactStore(tmp_path)
    store.save(artifact)
    connection = initialize_database(tmp_path / "app.sqlite3")
    _prepare(connection)
    connection.close()
    script = textwrap.dedent(
        """
        import importlib.abc
        import os
        import sys
        from pathlib import Path
        forbidden = {"sklearn", "numpy", "scipy", "joblib", "threadpoolctl", "narwhals"}
        class Guard(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if fullname.split(".")[0] in forbidden or fullname.endswith((
                    ".personalization_training", ".personalization_maintenance"
                )):
                    raise AssertionError("Training import attempted: " + fullname)
                return None
        sys.meta_path.insert(0, Guard())
        sys.path.insert(0, sys.argv[1])
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton
        from ai_laptop_hunter.presentation import main
        from ai_laptop_hunter.application.local_settings import (
            LocalSettingsService, PersonalizationPreferences,
        )
        from ai_laptop_hunter.application.personalization_health import (
            EvaluateProspectiveShadowHealth,
        )
        from ai_laptop_hunter.infrastructure.personalization_artifacts import (
            PersonalizationArtifactStore,
        )
        from ai_laptop_hunter.infrastructure.repositories.personalization import (
            SQLitePersonalizationRepository,
        )
        from ai_laptop_hunter.infrastructure.repositories.rating_feedback import (
            SQLiteRatingFeedbackRepository,
        )
        from ai_laptop_hunter.infrastructure.sqlite import initialize_database
        from ai_laptop_hunter.presentation.personalization_panel import PersonalizationPanel
        from ai_laptop_hunter.presentation.rating_feedback_panel import RatingFeedbackPanel
        from ai_laptop_hunter.presentation.settings_panel import SettingsPanel
        root = Path(sys.argv[2])
        app = QApplication([])
        connection = initialize_database(root / "app.sqlite3")
        store = PersonalizationArtifactStore(root)
        settings = LocalSettingsService(Path(sys.argv[3]), root / "local.toml", root)
        health = EvaluateProspectiveShadowHealth(SQLitePersonalizationRepository(connection))
        panel = PersonalizationPanel(store, health, settings, ranking_enabled=False)
        assert store.selection().selected_artifact_id is None
        store.select(sys.argv[4])
        panel.refresh()
        assert sys.argv[4][:12] in panel.findChild(QLabel, "personalizationSelection").text()
        store.rollback()
        settings_panel = SettingsPanel(settings)
        assert settings.current_personalization().ranking_enabled is False
        assert settings_panel.findChild(QCheckBox, "personalizationRankingEnabled") is None
        assert settings_panel.findChild(QPushButton, "savePersonalizationRanking") is None
        # Hidden product controls retain the explicit backend opt-in boundary.
        settings.save_personalization(PersonalizationPreferences(True))
        settings_panel.refresh()
        assert settings.current_personalization().ranking_enabled is True
        assert settings_panel.findChild(QCheckBox, "personalizationRankingEnabled") is None
        feedback = RatingFeedbackPanel(SQLiteRatingFeedbackRepository(connection))
        buttons = [b for b in feedback.findChildren(QPushButton) if b.property("feedbackLabel")]
        assert any(b.isEnabled() for b in buttons)
        # The real panel saves the exact displayed evaluation through its existing label flow.
        from PySide6.QtWidgets import QMessageBox, QTableWidget
        QMessageBox.information = lambda *args: None
        table = feedback.findChild(QTableWidget, "ratingFeedbackTable")
        row = next(i for i, item in enumerate(feedback._items) if item.can_label)
        table.selectRow(row)
        next(b for b in buttons if b.property("feedbackLabel") == "hot").click()
        assert connection.execute("SELECT COUNT(*) FROM listing_label_events").fetchone()[0] == 1
        assert not forbidden.intersection(sys.modules)
        settings_panel.shutdown()
        feedback.close()
        panel.close()
        settings_panel.close()
        connection.close()
        # Exercise full desktop creation/navigation/shutdown under the same import guard.
        sys.path.insert(0, str(Path(sys.argv[1]).parent / "tests"))
        os.chdir(Path(sys.argv[1]).parent)
        from test_ui_smoke import test_dashboard_constructs_all_tabs_offscreen
        test_dashboard_constructs_all_tabs_offscreen(root / "dashboard")
        assert not forbidden.intersection(sys.modules)
        """
    )
    completed = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(ROOT / "src"), str(tmp_path),
         str(ROOT / "config/default.toml"), artifact.artifact_id],
        cwd=tmp_path, capture_output=True, text=True, timeout=45, check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr

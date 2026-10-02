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

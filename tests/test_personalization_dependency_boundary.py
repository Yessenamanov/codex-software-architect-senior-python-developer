"""Offline training dependencies stay outside desktop imports and package installs."""

from __future__ import annotations

import re
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "module",
    [
        "ai_laptop_hunter.presentation.main",
        "ai_laptop_hunter.application.personalization_training",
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
    package_installs = re.findall(install_pattern, jobs["package-windows"])
    for name in ("build-windows-release.yml", "release-windows.yml"):
        source = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
        installs = re.findall(install_pattern, source)
        assert installs, f"No editable package install found in {name}"
        package_installs.extend(installs)
    assert package_installs == ["notifications,ocr,package"] * 3

from __future__ import annotations

import hashlib
import io
import tarfile
from pathlib import Path

import pytest

from scripts import prepare_ocr_models


def test_prepare_models_accepts_official_infer_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_name = "PP-OCRv6_medium_det"
    files = {
        "inference.json": b'{"Global": {}}',
        "inference.pdiparams": b"trained-model-data",
        "inference.yml": b"Global:\n  model_name: PP-OCRv6_medium_det\n",
    }
    expected = {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}
    archive = _build_archive(f"{model_name}_infer", files)

    monkeypatch.setattr(prepare_ocr_models, "MODELS", {model_name: expected})
    monkeypatch.setattr(
        prepare_ocr_models,
        "urlopen",
        lambda *_args, **_kwargs: io.BytesIO(archive),
    )

    destination = tmp_path / "models"
    prepare_ocr_models.prepare_models(destination)

    installed = destination / model_name
    assert {path.name for path in installed.iterdir()} == set(files)
    for name, content in files.items():
        assert (installed / name).read_bytes() == content


def test_prepare_models_rejects_unverified_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_name = "PP-OCRv6_medium_det"
    expected = {"inference.json": hashlib.sha256(b"expected").hexdigest()}
    archive = _build_archive(f"{model_name}_infer", {"inference.json": b"changed"})

    monkeypatch.setattr(prepare_ocr_models, "MODELS", {model_name: expected})
    monkeypatch.setattr(
        prepare_ocr_models,
        "urlopen",
        lambda *_args, **_kwargs: io.BytesIO(archive),
    )

    with pytest.raises(RuntimeError, match="failed checksum validation"):
        prepare_ocr_models.prepare_models(tmp_path / "models")


def _build_archive(root: str, files: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w") as bundle:
        for name, content in files.items():
            info = tarfile.TarInfo(f"{root}/{name}")
            info.size = len(content)
            bundle.addfile(info, io.BytesIO(content))
    return output.getvalue()

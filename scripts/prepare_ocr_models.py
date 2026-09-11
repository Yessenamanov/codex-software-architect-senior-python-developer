"""Download and verify the two pinned PP-OCRv6 inference models used by the app."""

from __future__ import annotations

import hashlib
import shutil
import tarfile
import tempfile
from pathlib import Path
from urllib.request import urlopen

BASE_URL = "https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0"
MODELS: dict[str, dict[str, str]] = {
    "PP-OCRv6_medium_det": {
        "inference.json": "0f1a7ec35da36173529c7a60238b7f7919e3831929c3f700ad90ad4896adecd5",
        "inference.pdiparams": "85218d2e3d98f5a21c58b4220627be923a97aee5db3cc71f39536ab31ac53960",
        "inference.yml": "7298d5ead546584af2504d03355f881ac7a7bc0eb1e282d3e159277c1d0af871",
    },
    "PP-OCRv6_medium_rec": {
        "inference.json": "0b2e25e990bd072f1bf77d59d67d508bce6c4bd44af6624e0fb27d6da2cd00e8",
        "inference.pdiparams": "1b01c79a914587933f615569e75de54f2e638ebb5d3f3b3c1b38c24ede8c7319",
        "inference.yml": "991b700facf5b50a7de193468207d5f4255b538dde0d312ae3b7c7a9b6873129",
    },
}


def prepare_models(destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for model_name, expected_files in MODELS.items():
        target = destination / model_name
        if _verified(target, expected_files):
            print(f"Verified existing OCR model: {model_name}")
            continue
        _download_model(model_name, target, expected_files)


def _download_model(model_name: str, target: Path, expected_files: dict[str, str]) -> None:
    url = f"{BASE_URL}/{model_name}_infer.tar"
    with tempfile.TemporaryDirectory(prefix="ai-laptop-hunter-ocr-") as temporary_text:
        temporary = Path(temporary_text)
        archive = temporary / f"{model_name}.tar"
        with urlopen(url, timeout=120) as response, archive.open("wb") as output:
            shutil.copyfileobj(response, output)
        extracted = temporary / "extracted"
        extracted.mkdir()
        with tarfile.open(archive) as bundle:
            bundle.extractall(extracted, filter="data")
        candidates = {
            path.parent
            for filename in expected_files
            for path in extracted.rglob(filename)
            if path.is_file()
        }
        verified_sources = [
            directory for directory in candidates if _verified(directory, expected_files)
        ]
        if len(verified_sources) != 1:
            raise RuntimeError(f"Downloaded OCR model failed checksum validation: {model_name}")
        source = verified_sources[0]
        staged = destination_sibling(target)
        shutil.copytree(source, staged)
        if target.exists():
            shutil.rmtree(target)
        staged.replace(target)
    print(f"Downloaded and verified OCR model: {model_name}")


def destination_sibling(target: Path) -> Path:
    staged = target.with_name(f".{target.name}.new")
    if staged.exists():
        shutil.rmtree(staged)
    return staged


def _verified(directory: Path, expected_files: dict[str, str]) -> bool:
    return all(
        (directory / name).is_file() and _sha256(directory / name) == expected_hash
        for name, expected_hash in expected_files.items()
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


if __name__ == "__main__":
    prepare_models(Path("data/ocr-runtime/paddlex/official_models"))

import sys
from concurrent.futures import CancelledError
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from ai_laptop_hunter.domain.errors import ExternalServiceError
from ai_laptop_hunter.infrastructure.ocr.paddle import PaddleOcrAdapter, create_local_paddle_ocr


class _FakeResult:
    json = {"rec_texts": ["CPU: i5", ""], "rec_scores": [0.98, 0.1]}


class _FakeEngine:
    def predict(self, image_path: str) -> list[_FakeResult]:
        return [_FakeResult()]


class _NestedFakeResult:
    json = {"res": {"rec_texts": ["RAM: 16 GB"], "rec_scores": [0.91]}}


class _NestedFakeEngine:
    def predict(self, image_path: str) -> list[_NestedFakeResult]:
        return [_NestedFakeResult()]


def test_adapter_returns_only_non_empty_recognized_lines(tmp_path: Path) -> None:
    image_path = tmp_path / "photo.jpg"
    image_path.touch()

    document = PaddleOcrAdapter(_FakeEngine()).recognize((image_path,))

    assert document.text == "CPU: i5"
    assert document.lines[0].confidence == 0.98
    assert document.lines[0].image_index == 1
    assert document.image_count == 1
    assert document.images[0].text == "CPU: i5"


def test_adapter_retains_empty_results_and_source_photo_order(tmp_path: Path) -> None:
    first = tmp_path / "first.jpg"
    second = tmp_path / "second.jpg"
    first.touch()
    second.touch()

    class _OrderedEngine:
        def predict(self, image_path: str) -> list[_FakeResult]:
            if Path(image_path).name == "second.jpg":
                return []
            return [_FakeResult()]

    document = PaddleOcrAdapter(_OrderedEngine()).recognize((first, second))

    assert document.image_count == 2
    assert tuple(image.image_index for image in document.images) == (1, 2)
    assert document.images[0].text == "CPU: i5"
    assert document.images[1].text == ""
    assert document.images[1].lines == ()


def test_adapter_accepts_current_nested_paddleocr_result(tmp_path: Path) -> None:
    image_path = tmp_path / "photo.jpg"
    image_path.touch()

    document = PaddleOcrAdapter(_NestedFakeEngine()).recognize((image_path,))

    assert document.text == "RAM: 16 GB"
    assert document.lines[0].confidence == 0.91


def test_adapter_stops_between_images_when_runtime_is_cancelled(tmp_path: Path) -> None:
    first = tmp_path / "first.jpg"
    second = tmp_path / "second.jpg"
    first.touch()
    second.touch()
    predicted: list[str] = []

    class _CancellingEngine:
        def predict(self, image_path: str) -> list[_FakeResult]:
            predicted.append(image_path)
            return [_FakeResult()]

    adapter = PaddleOcrAdapter(_CancellingEngine(), lambda: bool(predicted))

    with pytest.raises(CancelledError):
        adapter.recognize((first, second))

    assert predicted == [str(first)]


@pytest.mark.parametrize("score", [True, float("nan"), -0.1, 1.1])
def test_adapter_rejects_invalid_confidence(tmp_path: Path, score: object) -> None:
    image_path = tmp_path / "photo.jpg"
    image_path.touch()

    class _InvalidResult:
        json = {"rec_texts": ["CPU: i5"], "rec_scores": [score]}

    class _InvalidEngine:
        def predict(self, image_path: str) -> list[_InvalidResult]:
            return [_InvalidResult()]

    with pytest.raises(ExternalServiceError):
        PaddleOcrAdapter(_InvalidEngine()).recognize((image_path,))


def test_factory_uses_stable_windows_cpu_engine(monkeypatch: Any) -> None:
    captured: dict[str, object] = {}

    class _FakePaddleOcr:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    module = ModuleType("paddleocr")
    module.PaddleOCR = _FakePaddleOcr  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "paddleocr", module)

    adapter = create_local_paddle_ocr(language="en", device="cpu")

    assert isinstance(adapter, PaddleOcrAdapter)
    assert captured["engine"] == "paddle"
    assert captured["enable_mkldnn"] is False
    assert captured["device"] == "cpu"
    assert captured["cpu_threads"] == 2


def test_factory_uses_bundled_detection_and_recognition_models(
    monkeypatch: Any, tmp_path: Path
) -> None:
    captured: dict[str, object] = {}

    class _FakePaddleOcr:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    module = ModuleType("paddleocr")
    module.PaddleOCR = _FakePaddleOcr  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "paddleocr", module)
    for name in ("PP-OCRv6_medium_det", "PP-OCRv6_medium_rec"):
        (tmp_path / name).mkdir()

    create_local_paddle_ocr(language="en", device="cpu", model_root=tmp_path)

    assert captured["text_detection_model_dir"] == str(tmp_path / "PP-OCRv6_medium_det")
    assert captured["text_recognition_model_dir"] == str(tmp_path / "PP-OCRv6_medium_rec")


def test_factory_rejects_missing_bundled_model(monkeypatch: Any, tmp_path: Path) -> None:
    module = ModuleType("paddleocr")
    module.PaddleOCR = object  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "paddleocr", module)

    with pytest.raises(ExternalServiceError, match="PP-OCRv6_medium"):
        create_local_paddle_ocr(language="en", device="cpu", model_root=tmp_path)

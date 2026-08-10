from pathlib import Path

from ai_laptop_hunter.infrastructure.ocr.paddle import PaddleOcrAdapter


class _FakeResult:
    json = {"rec_texts": ["CPU: i5", ""], "rec_scores": [0.98, 0.1]}


class _FakeEngine:
    def predict(self, image_path: str) -> list[_FakeResult]:
        return [_FakeResult()]


def test_adapter_returns_only_non_empty_recognized_lines(tmp_path: Path) -> None:
    image_path = tmp_path / "photo.jpg"
    image_path.touch()

    document = PaddleOcrAdapter(_FakeEngine()).recognize((image_path,))

    assert document.text == "CPU: i5"
    assert document.lines[0].confidence == 0.98

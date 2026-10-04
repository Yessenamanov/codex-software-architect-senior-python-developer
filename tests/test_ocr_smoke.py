from pathlib import Path

import pytest

from ai_laptop_hunter.config.loader import load_settings
from ai_laptop_hunter.domain.ocr import OcrDocument, OcrLine
from ai_laptop_hunter.presentation.main import _smoke_ocr


@pytest.mark.parametrize("fails", [False, True])
def test_smoke_reuses_and_closes_real_process_client_boundary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fails: bool
) -> None:
    from ai_laptop_hunter.infrastructure.ocr import process

    events: list[str] = []

    class Client:
        def __init__(self, **kwargs: object) -> None:
            events.append("start")
            assert kwargs["model_root"] == tmp_path / "models"

        def recognize(self, paths: tuple[Path, ...]) -> OcrDocument:
            assert paths == (tmp_path / "input.png",)
            events.append("recognize")
            if fails:
                raise RuntimeError("startup failed")
            return OcrDocument(lines=(OcrLine("16 GB RAM", 0.99, 1),), image_count=1)

        def close(self) -> None:
            events.append("close")

    monkeypatch.setattr(process, "PaddleOcrProcessClient", Client)
    settings = load_settings(Path("config/default.toml"))
    result = _smoke_ocr(tmp_path / "runtime", tmp_path / "models", tmp_path / "input.png", settings)
    assert result == (5 if fails else 0)
    assert events == (
        ["start", "recognize", "close"] if fails else ["start", "recognize", "recognize", "close"]
    )

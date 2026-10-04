"""Local PaddleOCR 3.x adapter with validated result conversion."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from concurrent.futures import CancelledError
from importlib import import_module
from pathlib import Path
from typing import Any

from ai_laptop_hunter.domain.errors import ExternalServiceError
from ai_laptop_hunter.domain.ocr import OcrDocument, OcrLine
from ai_laptop_hunter.infrastructure.ocr.windows_probes import hidden_paddle_probes


class PaddleOcrAdapter:
    """Run one caller-provided local PaddleOCR engine over downloaded image files."""

    def __init__(
        self,
        engine: Any,
        cancellation_requested: Callable[[], bool] | None = None,
    ) -> None:
        self._engine = engine
        self._cancellation_requested = cancellation_requested or (lambda: False)

    def recognize(self, image_paths: tuple[Path, ...]) -> OcrDocument:
        """Recognize all supplied images and retain only non-empty, validated lines."""
        lines: list[OcrLine] = []
        for image_index, image_path in enumerate(image_paths, start=1):
            if self._cancellation_requested():
                raise CancelledError
            lines.extend(self._recognize_one(image_path, image_index))
        if self._cancellation_requested():
            raise CancelledError
        return OcrDocument(lines=tuple(lines), image_count=len(image_paths))

    def _recognize_one(self, image_path: Path, image_index: int) -> list[OcrLine]:
        if not image_path.is_file():
            raise ExternalServiceError(f"OCR input file does not exist: {image_path}")
        try:
            results = self._engine.predict(str(image_path))
        except Exception as error:
            raise ExternalServiceError("Local PaddleOCR inference failed") from error
        return [
            line
            for result in results
            for line in _lines_from_result(result, image_index=image_index)
        ]


def create_local_paddle_ocr(
    *,
    language: str | None,
    device: str | None,
    model_root: Path | None = None,
    cancellation_requested: Callable[[], bool] | None = None,
) -> PaddleOcrAdapter:
    """Create one local PaddleOCR 3.x engine inside the dedicated OCR child process."""
    with hidden_paddle_probes():
        return _create_local_paddle_ocr(
            language=language,
            device=device,
            model_root=model_root,
            cancellation_requested=cancellation_requested,
        )


def _create_local_paddle_ocr(
    *,
    language: str | None,
    device: str | None,
    model_root: Path | None,
    cancellation_requested: Callable[[], bool] | None,
) -> PaddleOcrAdapter:
    try:
        paddleocr = import_module("paddleocr")
    except ImportError as error:
        raise ExternalServiceError(
            "PaddleOCR is not installed; install the 'ocr' optional dependency"
        ) from error
    model_arguments: dict[str, str] = {}
    if model_root is not None:
        detection = model_root / "PP-OCRv6_medium_det"
        recognition = model_root / "PP-OCRv6_medium_rec"
        missing = [path.name for path in (detection, recognition) if not path.is_dir()]
        if missing:
            raise ExternalServiceError("Bundled OCR model files are missing: " + ", ".join(missing))
        model_arguments = {
            "text_detection_model_dir": str(detection),
            "text_recognition_model_dir": str(recognition),
        }
    language_arguments = {} if model_root is not None else {"lang": language}
    engine = paddleocr.PaddleOCR(
        device=device,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        enable_mkldnn=False,
        # The subprocess is intentionally single-threaded at both Paddle and BLAS/OpenMP
        # layers. Parallel OCR would compete with the Qt process on ordinary laptops.
        cpu_threads=1,
        engine="paddle",
        **language_arguments,
        **model_arguments,
    )
    return PaddleOcrAdapter(engine, cancellation_requested)


def _lines_from_result(result: object, *, image_index: int) -> Iterable[OcrLine]:
    payload = getattr(result, "json", None)
    if not isinstance(payload, dict):
        raise ExternalServiceError("PaddleOCR result does not expose a JSON mapping")
    result_payload = payload.get("res", payload)
    if not isinstance(result_payload, dict):
        raise ExternalServiceError("PaddleOCR result has an invalid result mapping")
    texts = result_payload.get("rec_texts")
    scores = result_payload.get("rec_scores")
    if not isinstance(texts, list) or not isinstance(scores, list) or len(texts) != len(scores):
        raise ExternalServiceError("PaddleOCR result has invalid recognised-text fields")
    lines: list[OcrLine] = []
    for text, score in zip(texts, scores, strict=True):
        if (
            not isinstance(text, str)
            or isinstance(score, bool)
            or not isinstance(score, (float, int))
        ):
            raise ExternalServiceError("PaddleOCR result contains an invalid text line")
        if text.strip():
            try:
                lines.append(
                    OcrLine(
                        text=text.strip(),
                        confidence=float(score),
                        image_index=image_index,
                    )
                )
            except ValueError as error:
                raise ExternalServiceError("PaddleOCR result contains invalid evidence") from error
    return lines

import pytest

from ai_laptop_hunter.domain.ocr import OcrDocument, OcrImageResult, OcrLine


def test_ocr_document_rejects_lines_outside_recorded_image_count() -> None:
    with pytest.raises(ValueError, match="does not cover"):
        OcrDocument(lines=(OcrLine("CPU", 0.9, image_index=2),), image_count=1)


@pytest.mark.parametrize("confidence", [True, float("nan"), -0.1, 1.1])
def test_ocr_evidence_rejects_invalid_confidence(confidence: object) -> None:
    with pytest.raises(ValueError, match="between 0 and 1"):
        OcrLine("CPU", confidence)  # type: ignore[arg-type]


def test_ocr_evidence_rejects_mismatched_image() -> None:
    with pytest.raises(ValueError, match="does not match"):
        OcrImageResult(image_index=2, lines=(OcrLine("RAM", 0.9, image_index=1),))

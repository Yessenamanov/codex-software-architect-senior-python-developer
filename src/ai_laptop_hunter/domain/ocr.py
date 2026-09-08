"""OCR output with per-image and per-line provenance and no assumed content."""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True, slots=True)
class OcrLine:
    """One text line recognized from a source image."""

    text: str
    confidence: float
    image_index: int = 1

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("OCR text line must not be empty")
        if (
            isinstance(self.confidence, bool)
            or not isinstance(self.confidence, (float, int))
            or not isfinite(self.confidence)
            or not 0 <= self.confidence <= 1
        ):
            raise ValueError("OCR confidence must be between 0 and 1")
        if isinstance(self.image_index, bool) or not isinstance(self.image_index, int):
            raise ValueError("OCR image index must be an integer")
        if self.image_index < 1:
            raise ValueError("OCR image index must start at 1")


@dataclass(frozen=True, slots=True)
class OcrImageResult:
    """Recognized lines for one source image in listing-photo order."""

    image_index: int
    lines: tuple[OcrLine, ...]

    def __post_init__(self) -> None:
        if isinstance(self.image_index, bool) or not isinstance(self.image_index, int):
            raise ValueError("OCR image index must be an integer")
        if self.image_index < 1:
            raise ValueError("OCR image index must start at 1")
        if any(line.image_index != self.image_index for line in self.lines):
            raise ValueError("OCR line image index does not match its image result")

    @property
    def text(self) -> str:
        """Return all recognized text from this image in source order."""
        return "\n".join(line.text for line in self.lines)


@dataclass(frozen=True, slots=True)
class OcrDocument:
    """Text recognised from one or more images."""

    lines: tuple[OcrLine, ...]
    image_count: int = 0

    def __post_init__(self) -> None:
        if isinstance(self.image_count, bool) or not isinstance(self.image_count, int):
            raise ValueError("OCR image count must be an integer")
        if self.image_count < 0:
            raise ValueError("OCR image count must not be negative")
        indexes = tuple(line.image_index for line in self.lines)
        if indexes != tuple(sorted(indexes)):
            raise ValueError("OCR lines must preserve source image order")
        highest_index = max(indexes, default=0)
        if self.image_count == 0 and highest_index:
            object.__setattr__(self, "image_count", highest_index)
        elif self.image_count < highest_index:
            raise ValueError("OCR image count does not cover every recognized line")

    @property
    def text(self) -> str:
        """Return source order text for the evidence-first analyzer."""
        return "\n".join(line.text for line in self.lines)

    @property
    def images(self) -> tuple[OcrImageResult, ...]:
        """Return one result per input image, including images with no recognized text."""
        grouped = {
            image_index: tuple(line for line in self.lines if line.image_index == image_index)
            for image_index in range(1, self.image_count + 1)
        }
        return tuple(
            OcrImageResult(image_index=image_index, lines=grouped[image_index])
            for image_index in range(1, self.image_count + 1)
        )
